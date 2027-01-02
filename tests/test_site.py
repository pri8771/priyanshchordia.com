from __future__ import annotations

import ast
import importlib.util
import json
import re
import unittest
from collections import deque
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("generate_site", ROOT / "scripts" / "generate_site.py")
assert SPEC and SPEC.loader
GEN = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GEN)


class GeneratorTests(unittest.TestCase):
    def test_markdown_keeps_heading_and_following_paragraph_separate(self) -> None:
        rendered = GEN.markdown("## Collection\nNothing is collected.\n\n- Local data\n- No account")
        self.assertEqual(
            rendered,
            "<h2>Collection</h2><p>Nothing is collected.</p>"
            "<ul><li>Local data</li><li>No account</li></ul>",
        )

    def test_markdown_preserves_fenced_code(self) -> None:
        rendered = GEN.markdown(
            "```python\n"
            "if ready:\n"
            "    print(\"ship it\")\n"
            "```"
        )
        self.assertIn('class="language-python"', rendered)
        self.assertIn("    print(&quot;ship it&quot;)", rendered)
        self.assertIn("white-space:pre", rendered)

    def test_draft_post_is_public_but_noindex(self) -> None:
        rendered = GEN.post_page({
            "slug": "draft-example",
            "title": "Draft example",
            "date": "2026-09-20",
            "series": "Own Your AI Stack",
            "status": "draft",
            "summary": "Example draft.",
            "body": "Working notes.",
            "minutes": 1,
        })
        self.assertIn("DRAFT", rendered)
        self.assertIn('name="robots" content="noindex,follow"', rendered)
        self.assertIn('href="https://priyanshchordia.com/blogs/draft-example/"', rendered)


    def test_draft_posts_are_listed_as_drafts_and_left_out_of_sitemap(self) -> None:
        draft = {"slug": "draft-example", "title": "Draft example", "date": "2026-11-25",
                 "status": "draft", "summary": "", "series": "", "body": "x", "minutes": 1}
        live = dict(draft, slug="live-example", title="Live example", status="published")
        index = GEN.journal_index([draft, live])
        self.assertIn("live-example", index)
        self.assertIn("draft-example", index)
        self.assertIn(">Drafts<", index)
        self.assertLess(index.index("live-example"), index.index(">Drafts<"))
        self.assertLess(index.index(">Drafts<"), index.index("draft-example"))
        self.assertIn("1 min / draft", index)
        sitemap = GEN.sitemap([], [draft, live], [])
        self.assertNotIn("draft-example", sitemap)
        self.assertIn("live-example", sitemap)
        self.assertIn('class="draft-banner"', GEN.post_page(draft))
        self.assertNotIn('class="draft-banner"', GEN.post_page(live))

    def test_legacy_journal_redirect_canonicalizes_to_blogs(self) -> None:
        rendered = GEN.legacy_blog_redirect("/blogs/repo-is-the-agent/", "../../")
        self.assertIn('href="https://priyanshchordia.com/blogs/repo-is-the-agent/"', rendered)
        self.assertIn('name="robots" content="noindex,follow"', rendered)
        self.assertIn('window.location.replace("/blogs/repo-is-the-agent/")', rendered)

    def test_private_blog_vault_is_unlisted_noindex_and_encrypted(self) -> None:
        rendered = GEN.private_blogs_page()
        self.assertIn('name="robots" content="noindex,follow"', rendered)
        self.assertIn('decryptFile(filenames, input.value)', rendered)
        self.assertNotIn("Building SwarmAI", rendered)

        private_files = sorted((ROOT / "data" / "private_blogs").iterdir())
        self.assertEqual(
            [path.name for path in private_files],
            ["04.json", "05.json", "06.1.part", "06.2.part", "06.3.part", "07.1.part", "07.2.part", "07.3.part"],
        )
        combined = "\n".join(path.read_text(encoding="utf-8") for path in private_files)
        self.assertNotIn("Building SwarmAI", combined)
        self.assertNotIn("Building My Own Inference Server", combined)
        self.assertIn('"ciphertext"', combined)

        sitemap = GEN.sitemap(GEN.load_products(), GEN.load_posts(), GEN.load_apps(GEN.load_products()))
        self.assertNotIn("/blogs/private/", sitemap)

    def test_inline_script_json_cannot_close_script_element(self) -> None:
        rendered = GEN.safe_script_json({"summary": "</script><script>alert(1)</script>"})
        self.assertNotIn("</script", rendered.lower())
        self.assertIn("\\u003c/script\\u003e", rendered)
        self.assertEqual(json.loads(rendered)["summary"], "</script><script>alert(1)</script>")

    def test_enabled_app_routes_have_explicit_public_metadata(self) -> None:
        products = GEN.load_products()
        apps = GEN.load_apps(products)
        enabled = [app for app in apps if app.get("route_enabled") is True]
        self.assertEqual(
            {app["slug"] for app in enabled},
            {"mala", "anjali", "svara", "roam", "hindsight", "aurafit"},
        )
        for app in enabled:
            with self.subTest(app=app["slug"]):
                self.assertRegex(str(app["support_contact"]), r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
                self.assertGreaterEqual(len(str(app["privacy_body"]).strip()), 200)
                if app.get("app_store_id") is not None:
                    self.assertRegex(str(app["app_store_id"]), r"^\d{9,12}$")
        self.assertEqual(
            {product["slug"] for product in products},
            {"mala", "anjali", "svara", "roam", "hindsight", "aurafit"},
        )

    def test_each_product_uses_the_shared_landing_system(self) -> None:
        products = GEN.load_products()
        landings = GEN.load_landing_pages(products)
        self.assertEqual(set(landings), {"mala", "anjali", "svara", "roam", "hindsight", "aurafit"})
        for product in products:
            slug = str(product["slug"])
            rendered = GEN.product_page(product, landings[slug], None)
            self.assertIn(f"product-system--{slug}", rendered)
            self.assertIn("Ask for a TestFlight invitation.", rendered)
            self.assertIn("data-waitlist", rendered)
            self.assertIn("product-features", rendered)
            self.assertIn("Screenshot pending", rendered)
            self.assertIn("I can unsubscribe at any time.", rendered)

    def test_released_apps_do_not_carry_beta_only_claims(self) -> None:
        products = GEN.load_products()
        landings = GEN.load_landing_pages(products)
        apps = {app["registry_slug"]: app for app in GEN.load_apps(products)}
        released = [p for p in products if apps[p["slug"]].get("app_store_id")]
        self.assertTrue(released)
        for product in released:
            with self.subTest(product=product["slug"]):
                rendered = GEN.product_page(product, landings[product["slug"]], apps[product["slug"]])
                for claim in ("TestFlight builds expire", "while testing", "No recorded audio"):
                    self.assertNotIn(claim, rendered)

    def test_post_pictures_reserve_their_space(self) -> None:
        picture = next((GEN.ASSETS / "blog-media").rglob("*.gif"))
        width, height = GEN.image_size(picture)
        path = "/" + picture.relative_to(GEN.ASSETS).as_posix()
        self.assertIn(f'width="{width}" height="{height}" loading="lazy"', GEN.markdown(f"![Alt]({path})"))
        self.assertEqual(GEN.image_size(GEN.ASSETS / "og-five-apps.png"), (1200, 630))
        self.assertIsNone(GEN.image_size(GEN.ASSETS / "missing.gif"))
        self.assertNotIn("width=", GEN.markdown("![Alt](/missing.gif)"))

    def test_published_posts_have_article_metadata(self) -> None:
        post = {"slug": "example", "title": "Example", "date": "2026-09-20", "series": "",
                "status": "published", "summary": "A summary.", "body": "x", "minutes": 1}
        rendered = GEN.post_page(post)
        self.assertIn('property="og:type" content="article"', rendered)
        payload = re.search(r'<script type="application/ld\+json">(.*?)</script>', rendered).group(1)
        data = json.loads(payload)
        self.assertEqual(data["@type"], "BlogPosting")
        self.assertEqual(data["datePublished"], "2026-09-20")
        self.assertNotIn("application/ld+json", GEN.post_page(dict(post, status="draft")))

    def test_unapproved_legal_copy_is_dated_as_draft_and_noindex(self) -> None:
        apps = GEN.load_apps(GEN.load_products())
        app = next(app for app in apps if app.get("route_enabled") is True)
        rendered = GEN.app_legal_page(app, "privacy")
        self.assertIn("Draft updated July 29, 2026", rendered)
        self.assertIn('name="robots" content="noindex,follow"', rendered)

    def test_overworld_projects_and_signals_are_reachable(self) -> None:
        source = (ROOT / "scripts" / "experiences" / "overworld.js").read_text(encoding="utf-8")

        def coordinate_array(pattern: str) -> list[list[int]]:
            match = re.search(pattern, source, re.S)
            self.assertIsNotNone(match)
            return ast.literal_eval(match.group(1))

        dimensions = re.search(r"var W = (\d+), H = (\d+), TUNNEL_ROW = (\d+);", source)
        self.assertIsNotNone(dimensions)
        width, height, tunnel_row = (int(value) for value in dimensions.groups())
        walls = coordinate_array(
            r"(\[\[[\d,\]\[\s]+\]\])\s*\.forEach\(function \(c\) \{ grid\[c\[1\]\]\[c\[0\]\] = \"#\";"
        )
        trees = coordinate_array(
            r"(\[\[[\d,\]\[\s]+\]\])\s*\.forEach\(function \(c\) \{ grid\[c\[1\]\]\[c\[0\]\] = \"T\";"
        )
        maze_blocks = coordinate_array(r"var MAZE_BLOCKS = (\[[\d,\]\[\s]+\]);")
        shards = coordinate_array(r"var SHARDS = (\[\[[\d,\]\[\s]+\]\]);")
        preferred_targets = coordinate_array(r"var PREFERRED_TARGETS = (\[[\d,\]\[\s]+\]);")
        bonus_match = re.search(r"var bonusKey = keyFor\((\d+),\s*(\d+)\)", source)
        self.assertIsNotNone(bonus_match)
        bonus = (int(bonus_match.group(1)), int(bonus_match.group(2)))

        blocked = {(x, 0) for x in range(width)} | {(x, height - 1) for x in range(width)}
        blocked |= {(0, y) for y in range(height)} | {(width - 1, y) for y in range(height)}
        blocked |= {(x, y) for y in range(2, 6) for x in range(2, 8)}
        blocked |= {tuple(pair) for pair in walls + trees}
        for x, y, block_width, block_height in maze_blocks:
            blocked |= {
                (block_x, block_y)
                for block_y in range(y, y + block_height)
                for block_x in range(x, x + block_width)
            }
        blocked -= {(x, tunnel_row) for x in range(width)}
        special_signals = [tuple(pair) for pair in shards] + [bonus]
        blocked -= set(special_signals)

        start = (16, tunnel_row)
        reached = {start}
        queue: deque[tuple[int, int]] = deque([start])
        ordered_reached: list[tuple[int, int]] = []
        while queue:
            x, y = queue.popleft()
            ordered_reached.append((x, y))
            neighbors = [(x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)]
            if y == tunnel_row:
                neighbors[0] = ((x - 1) % width, y)
                neighbors[1] = ((x + 1) % width, y)
            for nxt in neighbors:
                if nxt not in blocked and nxt not in reached:
                    reached.add(nxt)
                    queue.append(nxt)

        used: set[tuple[int, int]] = set()
        project_targets: list[tuple[int, int]] = []
        product_count = len(GEN.load_products())
        for preferred in map(tuple, preferred_targets[:product_count]):
            target = preferred if preferred in reached and preferred not in used else next(
                (
                    cell for cell in ordered_reached
                    if cell not in used
                    and cell != start
                    and abs(cell[0] - start[0]) + abs(cell[1] - start[1]) > 3
                ),
                None,
            )
            self.assertIsNotNone(target, "every product must receive a target")
            used.add(target)
            project_targets.append(target)

        self.assertEqual(len(project_targets), product_count)
        self.assertEqual(len(set(project_targets)), product_count)
        for target in project_targets + special_signals:
            with self.subTest(target=target):
                self.assertIn(target, reached)

        self.assertIn("window.location.assign(target.p.href)", source)
        self.assertNotIn("function openPortal", source)
        self.assertIn('if (e.persisted) window.location.reload();', source)
        self.assertIn('window.addEventListener("pageshow", onPageShow);', source)
        self.assertIn('window.removeEventListener("pageshow", onPageShow);', source)


if __name__ == "__main__":
    unittest.main()
