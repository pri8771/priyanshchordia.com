#!/usr/bin/env python3
"""Generate the dependency-free public site: catalog, journal, and app store pages.

Visual direction: "Signal Catalog" (design/concepts/signal-catalog.html on the
design-concepts branch). The site is a product catalogue plus a journal — it is
deliberately not a personal/biographical site.

Sources of truth:
  data/registry.public.json  sanitized product projection (never edit by hand)
  data/apps.json             per-app store metadata for privacy/support routes
  data/landing_pages.json    reviewed copy and three design directions per app
  content/posts/*.md         journal posts (front matter + markdown subset)
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import shutil
from datetime import date
from pathlib import Path
from urllib.parse import quote


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "registry.public.json"
APPS = ROOT / "data" / "apps.json"
LANDING_PAGES = ROOT / "data" / "landing_pages.json"
POSTS = ROOT / "content" / "posts"
PRIVATE_BLOGS = ROOT / "data" / "private_blogs"
OUT = ROOT / "site"
ASSETS = ROOT / "assets"
THEMES_DIR = ROOT / "scripts" / "themes"
EXPERIENCES_DIR = ROOT / "scripts" / "experiences"

# Set to the apex domain ONLY after DNS resolves to GitHub Pages. Emitting a
# CNAME file early makes Pages redirect github.io -> the domain, which darks
# the site until propagation completes. None = keep serving on github.io.
CUSTOM_DOMAIN: str | None = "priyanshchordia.com"

SITE_NAME = "priyanshchordia.com"
DESCRIPTION = "Six independent iOS apps: three on the App Store, three not out yet."
BASE_URL = f"https://{CUSTOM_DOMAIN or 'pri8771.github.io/priyanshchordia.com'}"
CANDIDATE_POLICY_DATE_ISO = "2026-07-29"
CANDIDATE_POLICY_DATE_LABEL = "July 29, 2026"

# Minimal inline favicon (dark rounded square, one dot — echoes the nav's status
# dot) so browser tabs aren't blank. No binary asset file, no external request,
# consistent with the rest of the site.
FAVICON = (
    "data:image/svg+xml,"
    "%3Csvg%20xmlns='http://www.w3.org/2000/svg'%20viewBox='0%200%2032%2032'%3E"
    "%3Crect%20width='32'%20height='32'%20rx='7'%20fill='%23141414'/%3E"
    "%3Ccircle%20cx='16'%20cy='16'%20r='6'%20fill='%23d7ff4a'/%3E"
    "%3C/svg%3E"
)

THEMES = [
    ("signal", "Signal Catalog"),
    ("editorial", "Editorial Ledger"),
    ("instrument", "Instrument Panel"),
    ("gallery", "Living Gallery"),
    ("monolith", "Monolith"),
    ("overworld", "Overworld"),
    ("unknown-signal", "Unknown Signal"),
    ("cabinet", "Cabinet"),
    ("parallel", "Parallel Universes"),
    ("workshop", "Hidden Workshop"),
    ("department", "Department"),
]


def _load_css() -> str:
    """Assemble the site stylesheet from scripts/themes/: base.css plus one
    file per theme, concatenated in THEMES order (base first). Keeping each
    theme's CSS in its own file is what makes them separately reviewable and
    editable -- the generated output is unchanged, just its source layout.
    """
    parts = [(THEMES_DIR / "base.css").read_text(encoding="utf-8")]
    for slug, _name in THEMES:
        parts.append((THEMES_DIR / f"{slug}.css").read_text(encoding="utf-8"))
    parts.append((THEMES_DIR / "finishing.css").read_text(encoding="utf-8"))
    parts.append((THEMES_DIR / "app-landings.css").read_text(encoding="utf-8"))
    parts.append((THEMES_DIR / "landing-system.css").read_text(encoding="utf-8"))
    return "\n".join(parts)

CSS = _load_css()
APP_THEMES_JS = (ROOT / "scripts" / "app-themes.js").read_text(encoding="utf-8")
WAITLIST_JS = (ROOT / "scripts" / "waitlist.js").read_text(encoding="utf-8")


def esc(value: object) -> str:
    return html.escape(str(value or ""))


# --------------------------------------------------------------------------
# data loading
# --------------------------------------------------------------------------

def load_products() -> list[dict[str, object]]:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    products = data.get("products", [])
    if not isinstance(products, list):
        raise ValueError("Public registry products must be a list")
    seen: set[str] = set()
    for product in products:
        if not isinstance(product, dict):
            raise ValueError("Every public registry product must be an object")
        slug = str(product.get("slug", ""))
        if not re.fullmatch(r"[a-z0-9-]+", slug):
            raise ValueError(f"Unsafe product slug: {slug!r}")
        if slug in seen:
            raise ValueError(f"Duplicate product slug: {slug!r}")
        seen.add(slug)
        for field in ("name", "summary", "stage", "portfolio_lane"):
            if not isinstance(product.get(field), str) or not str(product[field]).strip():
                raise ValueError(f"{slug}: missing or invalid {field}")
        if product.get("public_tier") not in {"featured", "lab"}:
            raise ValueError(f"Non-public tier entered public snapshot: {product.get('id')}")
    products.sort(key=lambda p: (p.get("public_tier") != "featured", str(p.get("name", ""))))
    return products


def load_apps(products: list[dict[str, object]]) -> list[dict[str, object]]:
    """Store metadata for App Store privacy/support routes.

    Route generation is explicit. An enabled route must map to one public
    product and provide app-specific privacy copy plus a real support contact.
    Legal approval is separate: unapproved routes are served with ``noindex``
    and omitted from the sitemap. Legal claims never use a generic fallback.
    """
    if not APPS.exists():
        return []
    apps = json.loads(APPS.read_text(encoding="utf-8")).get("apps", [])
    if not isinstance(apps, list):
        raise ValueError("App Store metadata apps must be a list")
    product_slugs = {str(product["slug"]) for product in products}
    seen: set[str] = set()
    seen_registry: set[str] = set()
    for app in apps:
        if not isinstance(app, dict):
            raise ValueError("Every App Store metadata entry must be an object")
        slug = str(app.get("slug", ""))
        if not re.fullmatch(r"[a-z0-9-]+", slug):
            raise ValueError(f"Unsafe app slug: {slug!r}")
        if slug in RESERVED_ROUTES:
            raise ValueError(f"App slug {slug!r} collides with a reserved top-level route")
        if slug in seen:
            raise ValueError(f"Duplicate app slug: {slug!r}")
        seen.add(slug)
        registry_slug = str(app.get("registry_slug", ""))
        if registry_slug not in product_slugs:
            raise ValueError(f"{slug}: unknown registry_slug {registry_slug!r}")
        if registry_slug in seen_registry:
            raise ValueError(f"Duplicate app registry mapping: {registry_slug!r}")
        seen_registry.add(registry_slug)
        if not str(app.get("name", "")).strip() or not str(app.get("store_name", "")).strip():
            raise ValueError(f"{slug}: missing name or store_name")
        contact = str(app.get("support_contact", ""))
        if contact and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", contact):
            raise ValueError(f"{slug}: invalid support_contact")
        app_store_id = app.get("app_store_id")
        if app_store_id not in (None, "") and not re.fullmatch(r"\d{9,12}", str(app_store_id)):
            raise ValueError(f"{slug}: invalid App Store ID")
        if not isinstance(app.get("route_enabled"), bool):
            raise ValueError(f"{slug}: route_enabled must be true or false")
        if not isinstance(app.get("legal_approved"), bool):
            raise ValueError(f"{slug}: legal_approved must be true or false")
        if app.get("legal_approved") is True and app.get("route_enabled") is not True:
            raise ValueError(f"{slug}: legal approval requires an enabled route")
        policy_effective_date = app.get("policy_effective_date")
        if policy_effective_date not in (None, ""):
            try:
                date.fromisoformat(str(policy_effective_date))
            except ValueError as exc:
                raise ValueError(f"{slug}: policy_effective_date must be YYYY-MM-DD") from exc
        if app.get("legal_approved") is True and policy_effective_date in (None, ""):
            raise ValueError(f"{slug}: approved legal copy requires policy_effective_date")
        if app.get("route_enabled") is True:
            if not contact or "example.com" in contact or "TODO" in contact.upper():
                raise ValueError(f"{slug}: enabled route has unresolved support_contact")
            privacy_body = app.get("privacy_body")
            if not isinstance(privacy_body, str) or len(privacy_body.strip()) < 200:
                raise ValueError(f"{slug}: enabled route requires an app-specific privacy_body")
    return apps


def load_landing_pages(products: list[dict[str, object]]) -> dict[str, dict[str, object]]:
    """Load reviewed public landing-page copy and exactly three themes per app."""
    payload = json.loads(LANDING_PAGES.read_text(encoding="utf-8"))
    apps = payload.get("apps")
    if not isinstance(apps, dict):
        raise ValueError("Landing-page data must contain an apps object")
    product_slugs = {str(product["slug"]) for product in products}
    if set(apps) != product_slugs:
        missing = sorted(product_slugs - set(apps))
        extra = sorted(set(apps) - product_slugs)
        raise ValueError(f"Landing-page/product mismatch; missing={missing}, extra={extra}")
    seen_themes: set[str] = set()
    required_text = ("eyebrow", "headline", "lede", "audience", "privacy", "limitation", "cta")
    for slug, landing in apps.items():
        if not isinstance(landing, dict):
            raise ValueError(f"{slug}: landing page must be an object")
        for field in required_text:
            if not isinstance(landing.get(field), str) or not str(landing[field]).strip():
                raise ValueError(f"{slug}: missing landing-page field {field}")
        benefits = landing.get("benefits")
        if not isinstance(benefits, list) or len(benefits) != 3:
            raise ValueError(f"{slug}: exactly three benefits are required")
        for benefit in benefits:
            if not isinstance(benefit, dict) or not all(
                isinstance(benefit.get(field), str) and str(benefit[field]).strip()
                for field in ("title", "body")
            ):
                raise ValueError(f"{slug}: invalid benefit")
        steps = landing.get("steps")
        if not isinstance(steps, list) or len(steps) != 3 or not all(
            isinstance(step, str) and step.strip() for step in steps
        ):
            raise ValueError(f"{slug}: exactly three non-empty steps are required")
        themes = landing.get("themes")
        if not isinstance(themes, list) or len(themes) != 3:
            raise ValueError(f"{slug}: exactly three themes are required")
        for theme in themes:
            if not isinstance(theme, dict):
                raise ValueError(f"{slug}: invalid theme")
            theme_id = str(theme.get("id", ""))
            if not re.fullmatch(rf"{re.escape(slug)}-0[1-3]", theme_id):
                raise ValueError(f"{slug}: invalid theme id {theme_id!r}")
            if theme_id in seen_themes:
                raise ValueError(f"Duplicate app theme id: {theme_id}")
            seen_themes.add(theme_id)
            for field in ("name", "principle", "icon"):
                if not isinstance(theme.get(field), str) or not str(theme[field]).strip():
                    raise ValueError(f"{slug}: theme {theme_id} missing {field}")
    return apps


RESERVED_ROUTES = {"products", "journal", "blogs", "apps", "assets", "static", "index"}


FRONT_MATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.S)


def load_posts() -> list[dict[str, object]]:
    if not POSTS.exists():
        return []
    posts: list[dict[str, object]] = []
    seen: set[str] = set()
    for path in sorted(POSTS.glob("*.md")):
        if path.stem.startswith("_") or path.name.lower() == "readme.md":
            continue  # docs, not posts
        raw = path.read_text(encoding="utf-8")
        match = FRONT_MATTER.match(raw)
        if not match:
            raise ValueError(f"{path.name}: missing front matter (--- title/date --- block)")
        meta: dict[str, str] = {}
        for line in match.group(1).splitlines():
            if ":" in line:
                key, _, value = line.partition(":")
                meta[key.strip()] = value.strip().strip('"')
        slug = meta.get("slug") or path.stem
        if not re.fullmatch(r"[a-z0-9-]+", slug):
            raise ValueError(f"{path.name}: unsafe slug {slug!r}")
        if slug in seen:
            raise ValueError(f"{path.name}: duplicate post slug {slug!r}")
        seen.add(slug)
        body = match.group(2)
        status = (meta.get("status") or "published").lower()
        if status not in {"published", "draft"}:
            raise ValueError(f"{path.name}: status must be published or draft")
        posts.append({
            "slug": slug,
            "title": meta.get("title") or path.stem.replace("-", " ").title(),
            "date": meta.get("date", ""),
            "summary": meta.get("summary", ""),
            "series": meta.get("series", ""),
            "status": status,
            "body": body,
            "minutes": max(1, round(len(body.split()) / 200)),
        })
    posts.sort(key=lambda p: str(p.get("date", "")), reverse=True)
    return posts


# --------------------------------------------------------------------------
# tiny markdown subset — no third-party dependencies on the Pages runner
# --------------------------------------------------------------------------

def inline(text: str) -> str:
    out = esc(text)
    out = re.sub(r"`([^`]+)`", r"<code>\1</code>", out)
    out = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+|/[^\s)]*)\)", r'<a href="\2">\1</a>', out)
    out = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", out)
    out = re.sub(r"(?<![*\w])\*([^*]+)\*(?!\w)", r"<em>\1</em>", out)
    return out


def markdown(body: str) -> str:
    """Render the deliberately small Markdown subset used by public copy.

    Headings are line-delimited rather than blank-block-delimited. Fenced code
    blocks preserve whitespace and are escaped as literal code rather than
    passing through inline Markdown formatting.
    """
    blocks: list[str] = []
    paragraph: list[str] = []
    items: list[str] = []
    quote: list[str] = []
    numbered: list[str] = []
    code_lines: list[str] = []
    code_language = ""
    in_code = False

    def flush_paragraph() -> None:
        if paragraph:
            blocks.append(f"<p>{inline(' '.join(paragraph))}</p>")
            paragraph.clear()

    def flush_list() -> None:
        if items:
            blocks.append("<ul>" + "".join(f"<li>{inline(item)}</li>" for item in items) + "</ul>")
            items.clear()

    def flush_quote() -> None:
        if quote:
            blocks.append(
                '<blockquote style="margin:24px 0;padding:2px 0 2px 18px;border-left:3px solid currentColor"><p>'
                + inline(" ".join(quote))
                + "</p></blockquote>"
            )
            quote.clear()

    def flush_numbered() -> None:
        if numbered:
            blocks.append("<ol>" + "".join(f"<li>{inline(item)}</li>" for item in numbered) + "</ol>")
            numbered.clear()

    def flush_code() -> None:
        nonlocal code_language
        if not code_lines and not in_code:
            return
        language = re.sub(r"[^A-Za-z0-9_+.-]", "", code_language)
        language_attr = f' class="language-{esc(language)}"' if language else ""
        source = html.escape("\n".join(code_lines))
        blocks.append(
            '<pre style="margin:24px 0;padding:18px 20px;overflow-x:auto;'
            'border:1px solid currentColor;line-height:1.55;text-align:left">'
            f'<code{language_attr} style="white-space:pre;overflow-wrap:normal">{source}</code></pre>'
        )
        code_lines.clear()
        code_language = ""

    def flush_blocks() -> None:
        flush_paragraph()
        flush_list()
        flush_quote()
        flush_numbered()

    for raw_line in body.strip().splitlines():
        line = raw_line.strip()
        if in_code:
            if line.startswith("```"):
                in_code = False
                flush_code()
            else:
                code_lines.append(raw_line)
            continue
        picture = re.match(r"^!\[([^\]]*)\]\((/[A-Za-z0-9/_.-]+\.(?:gif|png|jpg))\)$", line)
        numbered_item = re.match(r"^(\d+)\. ", line)
        if line.startswith("```"):
            flush_blocks()
            code_language = line[3:].strip()
            in_code = True
        elif not line:
            flush_blocks()
        elif line.startswith(("### ", "## ", "# ")):
            flush_blocks()
            if line.startswith("### "):
                blocks.append(f"<h3>{inline(line[4:].strip())}</h3>")
            else:
                heading = line[3:] if line.startswith("## ") else line[2:]
                blocks.append(f"<h2>{inline(heading.strip())}</h2>")
        elif line.startswith(("- ", "* ")):
            flush_paragraph()
            flush_quote()
            flush_numbered()
            items.append(line[2:].strip())
        elif line.startswith(">"):
            flush_paragraph()
            flush_list()
            flush_numbered()
            quote.append(line.lstrip(">").strip())
        elif numbered_item:
            flush_paragraph()
            flush_list()
            flush_quote()
            numbered.append(line[numbered_item.end():])
        elif picture and not picture.group(2).startswith("//"):
            flush_blocks()
            blocks.append(
                '<figure style="margin:28px 0">'
                f'<img src="{esc(picture.group(2))}" alt="{esc(picture.group(1))}" '
                'style="display:block;max-width:100%;height:auto"></figure>'
            )
        elif re.fullmatch(r"!\[[^\]]*\]\(.*\)", line):
            flush_blocks()
            blocks.append(f"<p>{esc(line)}</p>")
        else:
            flush_list()
            flush_quote()
            flush_numbered()
            paragraph.append(line)
    flush_blocks()
    if in_code:
        in_code = False
        flush_code()
    return "".join(blocks)


def safe_script_json(value: object) -> str:
    """JSON safe to embed in an HTML script element.

    Escaping the HTML-significant characters prevents a registry value
    containing ``</script>`` from ending the payload and creating executable
    markup. The Unicode separators are escaped for older JavaScript parsers.
    """
    return (
        json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


# --------------------------------------------------------------------------
# page chrome
# --------------------------------------------------------------------------

def asset_hash(text: str) -> str:
    """Short content hash so a deploy always invalidates cached CSS/JS."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]


EXPERIENCE_FILES = ["unknown-signal", "overworld", "cabinet", "parallel"]


def _load_js() -> str:
    """Assemble scripts/experiences.js from scripts/experiences/: common.js
    (shared IIFE setup -- product data, root/host handles, the `el()` helper)
    first, then one file per interactive experience, then dispatch.js (the
    REGISTRY/`sync()` router plus the closing of the shared IIFE opened by
    common.js). common.js and dispatch.js are two halves of one wrapper, not
    two independent modules -- the whole original file is a single IIFE, so
    the opening half must load first and the closing half must load last for
    the concatenated result to parse. The four experience files sandwiched
    between them are order-independent (top-level function declarations are
    hoisted within that shared scope). Keeping each experience in its own
    file is what makes them separately reviewable and editable -- the
    generated output is unchanged, just its source layout.
    """
    parts = [(EXPERIENCES_DIR / "common.js").read_text(encoding="utf-8")]
    for slug in EXPERIENCE_FILES:
        parts.append((EXPERIENCES_DIR / f"{slug}.js").read_text(encoding="utf-8"))
    parts.append((EXPERIENCES_DIR / "dispatch.js").read_text(encoding="utf-8"))
    return "\n".join(parts)


EXPERIENCES = _load_js()
CSS_V = ""
XP_V = ""
APP_THEME_V = ""


DEFAULT_THEME = "unknown-signal"


HOME_THEMES = [("orbit", "Orbit"), *THEMES]


def options_html(homepage: bool = False) -> str:
    default = "orbit" if homepage else DEFAULT_THEME
    return "".join(
        f'<option value="{k}"{" selected" if k == default else ""}>{v}</option>'
        for k, v in (HOME_THEMES if homepage else THEMES)
    )


def canonical_url(path: str) -> str:
    normalized = "/" + path.strip("/")
    if normalized != "/" and "." not in normalized.rsplit("/", 1)[-1]:
        normalized += "/"
    return BASE_URL + normalized


def chrome(title: str, body: str, prefix: str = "", active: str = "",
           description: str = DESCRIPTION, extra: str = "", path: str = "/",
           fixed_theme: str | None = None, robots: str = "index,follow",
           structured_data: object | None = None, body_class: str = "") -> str:
    def nav_attrs(name: str) -> str:
        return ' class="active" aria-current="page"' if active == name else ""

    homepage = body_class == "catalogue"
    options = options_html(homepage)
    theme = fixed_theme or ("orbit" if homepage else DEFAULT_THEME)
    designs = HOME_THEMES if homepage else THEMES
    allowed = safe_script_json([slug for slug, _name in designs])
    home_style = ""
    if homepage:
        home_style = "<style>" + (THEMES_DIR / "orbit.css").read_text(encoding="utf-8") + "</style>"
    if fixed_theme:
        preload = ""
        switcher = ""
        theme_control = ""
    else:
        # Applied in <head> so a valid stored theme paints on the first frame.
        preload = (
            "<script>(function(){var a=" + allowed + ";try{var t=localStorage.getItem('pc-theme');"
            "if(a.indexOf(t)>=0)document.documentElement.setAttribute('data-theme',t);"
            "else if(t)localStorage.removeItem('pc-theme')}catch(e){}})()</script>"
        )
        switcher = (
            "<script>(function(){var a=" + allowed + ",ss=[].slice.call(document.querySelectorAll('.themer'));"
            "if(!ss.length)return;try{var t=localStorage.getItem('pc-theme');"
            "if(a.indexOf(t)>=0)ss.forEach(function(s){s.value=t})}catch(e){}"
            "ss.forEach(function(s){s.addEventListener('change',function(){var v=s.value;"
            "if(a.indexOf(v)<0)return;document.documentElement.setAttribute('data-theme',v);"
            "ss.forEach(function(o){o.value=v});try{localStorage.setItem('pc-theme',v)}catch(e){}"
            "requestAnimationFrame(function(){var xp=document.documentElement.classList.contains('has-xp');"
            "var target=document.querySelector(xp?'#themer2':'#themer');"
            "if(target&&target!==document.activeElement)target.focus()})})})})()</script>"
        )
        theme_control = f'<select id="themer" class="themer" aria-label="Site design">{options}</select>'

    url = canonical_url(path)
    social_asset = "og-five-apps.png"
    social_alt = "Five apps, fifteen directions: abstract marks for Mala, Anjali, Svara, Roam, and Hindsight."
    social_image = (
        f'<meta property="og:image" content="{BASE_URL}/{social_asset}">'
        '<meta property="og:image:width" content="1200">'
        '<meta property="og:image:height" content="630">'
        f'<meta property="og:image:alt" content="{esc(social_alt)}">'
        f'<meta name="twitter:image" content="{BASE_URL}/{social_asset}">'
        f'<meta name="twitter:image:alt" content="{esc(social_alt)}">'
        if (ASSETS / social_asset).exists() else ""
    )
    json_ld = (
        f'<script type="application/ld+json">{safe_script_json(structured_data)}</script>'
        if structured_data is not None else ""
    )
    body_attr = f' class="{esc(body_class)}"' if body_class else ""
    return f"""<!doctype html>
<html lang="en" data-theme="{theme}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="description" content="{esc(description)}"><meta name="robots" content="{esc(robots)}">
<meta name="color-scheme" content="dark light"><meta name="theme-color" content="#0a0806">
<link rel="canonical" href="{url}">
<meta property="og:type" content="website"><meta property="og:site_name" content="{esc(SITE_NAME)}">
<meta property="og:title" content="{esc(title)}"><meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{url}">{social_image}
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{esc(title)}">
<meta name="twitter:description" content="{esc(description)}">
<title>{esc(title)}</title>{preload}<link rel="icon" href="{FAVICON}" type="image/svg+xml">
<link rel="stylesheet" href="{prefix}styles.css?v={CSS_V}">{home_style}</head>
<body{body_attr}><a class="skip" href="#main">Skip to content</a><div class="wrap">
<header class="top"><div class="left">
{theme_control}
<a class="brand" href="{prefix}index.html">P/C <span class="status" aria-hidden="true">&#9679;</span></a></div>
<nav aria-label="Primary"><a{nav_attrs('work')} href="{prefix}index.html#work">Work</a><a{nav_attrs('apps')} href="{prefix}apps/">App URLs</a><a{nav_attrs('blogs')} href="{prefix}blogs/">Blogs</a></nav></header>
<main id="main">{body}</main>
<footer><span>{esc(SITE_NAME)}</span><span>Independent software, built with privacy in mind.</span></footer>
</div>{extra}{switcher}{json_ld}</body></html>"""


def product_tile(product: dict[str, object], index: int, prefix: str = "") -> str:
    lane = str(product.get("portfolio_lane", "software")).replace("-", " ")
    return (
        f'<a class="product" href="{prefix}products/{esc(product["slug"])}/">'
        f'<span class="num">{index:02d}</span><h3>{esc(product["name"])}</h3>'
        f'<p>{esc(product["summary"])}</p>'
        f'<span class="meta">{esc(lane)} / {esc(product.get("public_tier", ""))}</span></a>'
    )



def entry_row(post: dict[str, object], index: int, prefix: str = "") -> str:
    status = " / draft" if post.get("status") == "draft" else ""
    return (
        f'<a class="entry" href="{prefix}blogs/{esc(post["slug"])}/">'
        f'<span>{index:03d}</span><strong>{esc(post["title"])}</strong>'
        f'<span>{esc(post["minutes"])} min{status}</span></a>'
    )

def orbit_plate() -> str:
    """Seven inclined paths and their satellites around a single sun."""
    paths = []
    for index in range(7):
        angle = index * 180 / 7
        x = 181 if index % 2 == 0 else -181
        paths.append(
            f'<g transform="rotate({angle:.3f})">'
            '<ellipse rx="181" ry="74" fill="none" stroke="currentColor" stroke-opacity=".56"/>'
            f'<circle cx="{x}" r="7" fill="var(--paper)" stroke="currentColor" stroke-width="2"/>'
            f'<circle cx="{x}" r="3" fill="currentColor"/></g>'
        )
    return (
        '<svg class="orbit-plate" aria-hidden="true" focusable="false" viewBox="-220 -220 440 440">'
        '<circle r="202" fill="none" stroke="currentColor" stroke-dasharray="1 5" opacity=".6"/>'
        + "".join(paths)
        + '<circle r="40" fill="none" stroke="var(--flare)" stroke-dasharray="1 3"/>'
        '<circle r="30" fill="var(--flare)"/></svg>'
    )


def home_status(products: list[dict[str, object]], apps: list[dict[str, object]]) -> tuple[str, str]:
    ids = {str(a.get("registry_slug") or a.get("slug")): a.get("app_store_id") for a in apps}
    live, soon = [], []
    for p in products:
        sid = ids.get(str(p["slug"]))
        if sid:
            live.append(
                f'<li><a href="https://apps.apple.com/app/id{esc(sid)}" rel="external">'
                f'{esc(p["name"])}</a></li>'
            )
        else:
            soon.append(f'<li>{esc(p["name"])}</li>')
    words = {1: "One", 2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six"}
    n = lambda k: words.get(k, str(k))
    lede = (
        f"{len(products)} independent iOS apps, built one at a time. "
        f"{n(len(live))} {'is' if len(live) == 1 else 'are'} on the App Store; "
        f"{n(len(soon)).lower()} {'is' if len(soon) == 1 else 'are'} not out yet."
    )
    block = (
        '<section class="app-status" aria-label="App availability">'
        f'<div><span class="label">On the App Store</span><ul>{"".join(live)}</ul></div>'
        f'<div><span class="label">Not out yet</span><ul>{"".join(soon)}</ul></div></section>'
    )
    return lede, block


def home(products: list[dict[str, object]], posts: list[dict[str, object]], apps: list[dict[str, object]]) -> str:
    lede, status_block = home_status(products, apps)
    store_ids = {str(a.get("registry_slug") or a.get("slug")): a.get("app_store_id") for a in apps}
    tiles = "".join(product_tile(p, i + 1) for i, p in enumerate(products))
    if posts:
        rows = "".join(entry_row(p, i + 1) for i, p in enumerate(posts[:5]))
        journal = f'<div class="journal-index">{rows}</div>'
    else:
        journal = '<p class="empty">Writing will appear here as it is published.</p>'
    body = f"""<section class="hero"><div><div class="kicker">Priyansh Chordia / Studio</div>
<h1>1 human,<br> <em>7 bots.</em></h1></div>
{orbit_plate()}
<p class="lede">{esc(lede)}</p></section>
{status_block}
<section id="work"><div class="section-head"><span class="label">01 / Software</span><h2>iOS apps</h2></div>
<div class="products">{tiles}</div></section>
<section id="blogs"><div class="section-head"><span class="label">02 / Blogs</span><h2>Studio notes</h2></div>
{journal}</section>"""
    payload = safe_script_json([
        {"name": p["name"], "summary": p["summary"], "href": f"products/{p['slug']}/",
         "lane": str(p.get("portfolio_lane", "")).replace("-", " "),
         "store": (f"https://apps.apple.com/app/id{store_ids[str(p['slug'])]}"
                   if store_ids.get(str(p["slug"])) else "")}
        for p in products
    ])
    extra = (
        '<select id="themer2" class="themer xp-switch" aria-label="Design">' + options_html(True) + "</select>"
        '<div id="xp" class="xp"></div>'
        f'<script>window.__PRODUCTS={payload}</script>'
        f'<script src="experiences.js?v={XP_V}" defer></script>'
    )
    structured_data = {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": SITE_NAME,
        "url": BASE_URL + "/",
        "description": DESCRIPTION,
    }
    return chrome(
        "Priyansh Chordia — 1 human, 7 bots", body, active="work", extra=extra,
        body_class="catalogue",
        path="/", structured_data=structured_data,
    )


def landing_scene(theme: dict[str, object], active: bool) -> str:
    theme_id = str(theme["id"])
    hidden = "" if active else " hidden"
    return f"""<div class="app-scene scene-{esc(theme_id)}" data-app-scene="{esc(theme_id)}"{hidden}
aria-label="{esc(theme['name'])} visual concept">
<span class="scene-label">{esc(theme['name'])}</span>
<span class="scene-shape shape-a"></span><span class="scene-shape shape-b"></span>
<span class="scene-shape shape-c"></span><span class="scene-shape shape-d"></span>
<span class="scene-line line-a"></span><span class="scene-line line-b"></span>
<span class="scene-line line-c"></span><span class="scene-line line-d"></span>
<span class="scene-dot dot-a"></span><span class="scene-dot dot-b"></span>
<span class="scene-dot dot-c"></span><span class="scene-dot dot-d"></span>
<span class="scene-icon" aria-label="Icon direction: {esc(theme['icon'])}"><i></i><b></b></span>
</div>"""


def product_page(product: dict[str, object], landing: dict[str, object],
                 app: dict[str, object] | None = None) -> str:
    slug = str(product["slug"])
    name = str(product["name"])
    lane = str(product.get("portfolio_lane", "software")).replace("-", " ")
    subject = quote(f"{name} beta")
    system = {
        "mala": {
            "positioning": "A quiet digital mala.",
            "hero": "Keep your place. Feel each count. Finish without looking. One tap advances one bead — and the count survives a phone call, a locked screen, or the rest of the day.",
            "shots": "Five screens. That is the whole app.",
            "benefits": "Three things a physical mala already does well.",
            "steps": "Four steps, then you can put the screen away.",
            "trust": "There is no server to send anything to.",
            "fit": "Useful to a few people. Not to everyone.",
            "faq": "What Mala does, and what it will not do.",
            "features": ["Choose a round size", "Name it, or don't", "Tap to advance", "Finish without looking", "No account or cloud backend", "TestFlight builds expire"],
        },
        "anjali": {
            "positioning": "A sacred pause, not a session.",
            "hero": "One short prayer for the moment you are in — with the Devanagari, a transliteration, and a plain-English meaning on the same screen. Then you close the app.",
            "shots": "One prayer, held on one screen.",
            "benefits": "Built to be closed after the prayer.",
            "steps": "Three steps, then put it down.",
            "trust": "A prayer is not an event to be logged.",
            "fit": "A small app for a small moment.",
            "faq": "Asked, and answered honestly.",
            "features": ["Short on purpose", "Read it three ways", "Browse by moment", "Chant or silent", "Offline and accountless", "No recorded audio"],
        },
        "svara": {
            "positioning": "Practice. Learn. Return.",
            "hero": "A private daily companion for spiritual practice and cultural reconnection: short guided practices, an ordered learning path called Aaroh, and the stories behind what you already do.",
            "shots": "Something to do today, and somewhere it leads.",
            "benefits": "Rooted, private, and possible on a normal day.",
            "steps": "Four steps you will repeat.",
            "trust": "Local-first, and made by one person.",
            "fit": "Especially useful if you are finding your way back.",
            "faq": "What Svara claims, and what it does not.",
            "features": ["Start with today", "Follow Aaroh at your pace", "Read the why", "Return when ready", "No social feed", "Everything free while testing"],
        },
        "roam": {
            "positioning": "Your travels, coloured in.",
            "hero": "A private map of the places you have explored. Switch tracking on and Roam fills in supported U.S. Census ZIP Code Areas as you move. Anywhere else in the world, add countries and cities by hand.",
            "shots": "The same map, at six levels of zoom.",
            "benefits": "Detailed enough to be interesting. Private enough to keep.",
            "steps": "Four steps, and one of them is optional.",
            "trust": "Location history is the most sensitive data you own.",
            "fit": "Map people, mostly.",
            "faq": "The precise answers.",
            "features": ["Decide about tracking", "Travel", "Add the rest by hand", "Keep control of it", "Export and delete", "Synthetic map data in the preview"],
        },
        "aurafit": {
            "positioning": "An outfit check that stays on your phone.",
            "hero": "Capture or import a full-body photo and get a Fit Score for outfit, colour, pose, lighting, framing, and background — computed entirely on your iPhone. The photo never leaves the device.",
            "shots": "Scan, score, share if you want.",
            "benefits": "Honest feedback, with nobody else looking.",
            "steps": "Three steps before you head out.",
            "trust": "Your mirror photos are yours alone.",
            "fit": "For people who check the fit before they leave.",
            "faq": "What the score is, and what it is not.",
            "features": ["Scan a full-body photo", "Read the weighted Fit Score", "Follow concrete tips", "Keep a private history", "On-device analysis only", "Share only what you export"],
        },
        "hindsight": {
            "positioning": "Make the decision. Remember the reasoning.",
            "hero": "A private journal for learning how you decide. Write down what you believed and how sure you were — then come back when reality has answered, and grade the outcome and the process separately.",
            "shots": "Capture, wait, review.",
            "benefits": "Hindsight is only useful if it is honest.",
            "steps": "Four steps, spread over months.",
            "trust": "You will only be honest in it if nobody else can read it.",
            "fit": "People willing to be wrong on the record.",
            "faq": "What Build 1 is, and is not.",
            "features": ["Write the decision down", "Commit to a prediction", "Set a review date", "Review without flinching", "Insights stay on device", "Export and full deletion"],
        },
    }[slug]
    positioning = system["positioning"]
    hero_body = system["hero"]
    shots_heading = system["shots"]
    benefits_heading = system["benefits"]
    steps_heading = system["steps"]
    trust_heading = system["trust"]
    fit_heading = system["fit"]
    faq_heading = system["faq"]
    benefits = "".join(f'<article><span>{index + 1:02d}</span><h3>{esc(item["title"])}</h3><p>{esc(item["body"])}</p></article>' for index, item in enumerate(landing["benefits"]))
    steps = "".join(f'<li><span>{index + 1:02d}</span><p>{esc(item)}</p></li>' for index, item in enumerate(landing["steps"]))
    captions = {
        "mala": ["Practice surface", "Round complete", "Personal label", "Mala styles", "History"],
        "anjali": ["Prayer detail", "Browse by moment", "Chant or silent"],
        "svara": ["Today", "Aaroh path", "A practice", "Stories"],
        "roam": ["Coverage map", "Location choice", "Saved places", "Export summary"],
        "hindsight": ["New prediction", "Sealed entry", "Outcome review", "Reflection"],
        "aurafit": ["Scan", "Fit Score", "Coaching tips", "History"],
    }[slug]
    shot_files = {
        "mala": ["01-practice.png", "02-completion.png", "03-label.png", "04-style.png", "05-history.png"],
        "anjali": ["01-prayer.png", "02-moment.png", "03-chant.png"],
        "svara": ["01-today.png", "02-aaroh.png", "03-practice.png", "04-story.png"],
        "roam": ["01-map.png", "02-zcta.png", "03-places.png", "04-progress.png", "05-controls.png"],
        "hindsight": ["01-capture.png", "02-confidence.png", "03-review.png", "04-insights.png", "05-export.png"],
        "aurafit": ["01-scan.png", "02-score.png", "03-tips.png", "04-history.png"],
    }[slug]
    shot_parts = []
    for caption, filename in zip(captions, shot_files):
        asset = ASSETS / "apps" / slug / "shots" / filename
        image = (
            f'<img src="../../assets/apps/{esc(slug)}/shots/{esc(filename)}" '
            f'alt="{esc(caption)} in {esc(name)}" loading="lazy">'
            if asset.exists() else ""
        )
        placeholder = "" if image else "<span>Screenshot pending</span>"
        shot_parts.append(
            f'<figure><div class="product-shot" aria-label="{esc(caption)} screenshot placeholder">'
            f'{image}{placeholder}</div><figcaption>{esc(caption)}</figcaption></figure>'
        )
    shots = "".join(shot_parts)
    features = "".join(
        f'<div><dt>{esc(feature)}</dt><dd>{index + 1:02d}</dd></div>'
        for index, feature in enumerate(system["features"])
    )
    legal = (f'<a href="../../apps/{esc(app["slug"])}/privacy/">Privacy notice</a><a href="../../apps/{esc(app["slug"])}/support/">Support</a>' if app and app.get("route_enabled") is True else '<a href="mailto:support@priyanshchordia.com">Support</a>')
    app_store_id = app.get("app_store_id") if app else None
    on_app_store = bool(app_store_id)
    if on_app_store:
        store_url = f"https://apps.apple.com/us/app/{esc(slug)}/id{esc(app_store_id)}"
        hero_note = (
            f"Available on the App Store for iOS. No verified public TestFlight invitation "
            f"link is published on this page. {esc(landing['privacy'])}"
        )
        actions = (
            f'<a class="product-button" href="{store_url}" rel="noopener">View on the App Store</a>'
            f'<a class="product-button product-button--secondary" href="#waitlist">Express interest</a>'
            f'<a href="#how-it-works">See how it works <span aria-hidden="true">↓</span></a>'
        )
        interest_subject = quote(f"{name} early access")
        waitlist = f"""<section id="waitlist" class="product-waitlist"><div><p>Early access</p><h2>Express interest in {esc(name)}.</h2><p>No account is created. Share your email if you would like details when early access opens.</p></div><form data-waitlist data-app-name="{esc(name)}" data-app-slug="{esc(slug)}" data-intake-endpoint="https://primandir.com/api/intake" action="mailto:support@priyanshchordia.com?subject={interest_subject}" method="post"><label>Email address <em>(required)</em><input type="email" name="email" autocomplete="email" placeholder="you@example.com" required></label><label>First name <em>(optional)</em><input type="text" name="first_name" autocomplete="given-name"></label><label>Device and iOS version, or what you want to try <em>(optional)</em><textarea name="device" aria-describedby="device-hint"></textarea><small id="device-hint">Helps prioritise invitations across devices. Leave blank if you would rather not say.</small></label><label class="product-consent"><input type="checkbox" name="consent" required> Email me about early access and occasional updates for {esc(name)}. I can unsubscribe at any time.</label><button class="product-button" type="submit">Express interest in {esc(name)}</button><p class="waitlist-status" role="status" aria-live="polite" tabindex="-1"></p><p class="waitlist-fallback">The signup service is not connected yet. Email <a href="mailto:support@priyanshchordia.com?subject={interest_subject}">support@priyanshchordia.com</a> with the subject “{esc(name)} early access” and you will be added by hand.</p></form></section>"""
        faq = f"""<section class="product-faq"><div class="product-section-heading"><p>Questions and limits</p><h2>{esc(faq_heading)}</h2></div><details><summary>Can I download {esc(name)} from the App Store?</summary><p>Yes. {esc(name)} is listed on the App Store for iOS. This page does not publish a separate TestFlight invitation link.</p></details><details><summary>What happens after I express interest?</summary><p>Your email is used only for follow-up about {esc(name)} feedback or early-access coordination when appropriate. There is no queue position or promised timeline.</p></details><details><summary>What do you do with my email address?</summary><p>It is used only to send early-access details and occasional updates. You can ask to be removed at any time.</p></details><div class="product-limits"><p>Honest limitations</p><strong>{esc(landing['limitation'])}</strong></div></section>"""
        footer_status = f"{esc(name)} is available on the App Store; no public TestFlight link is published here."
        nav_waitlist = "Express interest"
        fit_label = "Who it is for"
        features_heading = "What ships today."
    else:
        hero_note = f"In TestFlight beta — not on the App Store yet. {esc(landing['privacy'])}"
        actions = (
            f'<a class="product-button" href="#waitlist">Join the waitlist</a>'
            f'<a href="#how-it-works">See how it works <span aria-hidden="true">↓</span></a>'
        )
        waitlist = f"""<section id="waitlist" class="product-waitlist"><div><p>Waitlist</p><h2>Ask for a TestFlight invitation.</h2><p>No account is created. Your email is stored only to send {esc(name)} beta invitations.</p></div><form data-waitlist data-app-name="{esc(name)}" action="mailto:support@priyanshchordia.com?subject={subject}" method="post"><label>Email address <em>(required)</em><input type="email" name="email" autocomplete="email" placeholder="you@example.com" required></label><label>First name <em>(optional)</em><input type="text" name="first_name" autocomplete="given-name"></label><label>Device and iOS version, or what you want to test <em>(optional)</em><textarea name="device" aria-describedby="device-hint"></textarea><small id="device-hint">Helps prioritise invitations across devices. Leave blank if you would rather not say.</small></label><label class="product-consent"><input type="checkbox" name="consent" required> Email me about TestFlight access and occasional updates for {esc(name)}. I can unsubscribe at any time.</label><button class="product-button" type="submit">Join the {esc(name)} waitlist</button><p class="waitlist-status" role="status" aria-live="polite" tabindex="-1"></p><p class="waitlist-fallback">The signup service is not connected yet. Email <a href="mailto:support@priyanshchordia.com?subject={subject}">support@priyanshchordia.com</a> with the subject “{esc(name)} beta” and you will be added by hand.</p></form></section>"""
        faq = f"""<section class="product-faq"><div class="product-section-heading"><p>Questions and limits</p><h2>{esc(faq_heading)}</h2></div><details><summary>Can I download {esc(name)} from the App Store?</summary><p>No. {esc(name)} is in TestFlight beta and is not available on the App Store yet.</p></details><details><summary>How soon will I get an invitation?</summary><p>Invitations are sent in small groups as testing capacity opens. There is no queue position or promised timeline.</p></details><details><summary>What do you do with my email address?</summary><p>It is used only to send beta invitations and occasional updates. You can ask to be removed at any time.</p></details><div class="product-limits"><p>Honest limitations</p><strong>{esc(landing['limitation'])}</strong></div></section>"""
        footer_status = f"{esc(name)} is in TestFlight beta and is not available on the App Store."
        nav_waitlist = "Join waitlist"
        fit_label = "Who the beta is for"
        features_heading = "Everything in the beta build."
    body = f"""<article class="product-system product-system--{esc(slug)}" data-app="{esc(slug)}">
<header class="product-nav"><a class="product-wordmark" href="../../index.html">Priyansh Chordia <span>· iOS</span></a><nav aria-label="Product"><a href="../../index.html#work">Products</a><a href="#top">{esc(name)}</a><a href="#waitlist">{esc(nav_waitlist)}</a></nav></header>
<div id="top"><section class="product-hero"><div><p class="product-kicker">{esc(name)}</p><h1>{esc(positioning)}</h1><p class="product-hero-body">{esc(hero_body)}</p><p class="product-hero-note">{hero_note}</p><div class="product-actions">{actions}</div></div><div class="product-motif" aria-hidden="true"><span></span><i></i><b></b></div></section>
<section class="product-shots"><div class="product-section-heading"><p>The app</p><h2>{esc(shots_heading)}</h2></div><div class="product-shots-grid">{shots}</div></section>
<section class="product-benefits"><div class="product-section-heading"><p>Why it exists</p><h2>{esc(benefits_heading)}</h2></div><div class="product-triad">{benefits}</div></section>
<section id="how-it-works" class="product-steps"><div class="product-section-heading"><p>How it works</p><h2>{esc(steps_heading)}</h2></div><ol>{steps}</ol></section>
<section class="product-trust"><div><p>Privacy and trust</p><h2>{esc(trust_heading)}</h2><p>{esc(landing['privacy'])}</p><div class="product-legal-links">{legal}</div></div><aside><p>Honest boundary</p><strong>{esc(landing['limitation'])}</strong></aside></section>
<section class="product-features"><div class="product-section-heading"><p>Feature highlights</p><h2>{esc(features_heading)}</h2></div><dl>{features}</dl></section>
<section class="product-fit"><div class="product-section-heading"><p>{esc(fit_label)}</p><h2>{esc(fit_heading)}</h2></div><div><article><h3>A good fit if you</h3><p>{esc(landing['audience'])}</p></article><article><h3>{esc(name)} is deliberately not</h3><p>{esc(landing['limitation'])}</p></article></div></section>
{waitlist}
{faq}
<footer class="product-footer"><p>More from this portfolio</p><h2>Independent iOS apps, built one at a time.</h2><div>{legal}<a href="../../index.html#work">All products</a><a href="mailto:support@priyanshchordia.com">support@priyanshchordia.com</a></div><small>© 2026 Priyansh Chordia. {footer_status}</small></footer></div></article>"""
    structured_data = {
        "@context": "https://schema.org",
        "@type": "SoftwareApplication",
        "name": str(product["name"]),
        "description": str(product["summary"]),
        "url": canonical_url(f"/products/{product['slug']}/"),
        "applicationCategory": lane.title(),
        "operatingSystem": "iOS" if app else "Not specified",
    }
    return chrome(
        f"{product['name']} — {SITE_NAME}", body, prefix="../../", active="work",
        description=str(product.get("summary", DESCRIPTION)),
        path=f"/products/{product['slug']}/", structured_data=structured_data,
        fixed_theme="signal", body_class="product-page",
        extra=f'<script src="../../waitlist.js?v={asset_hash(WAITLIST_JS)}" defer></script>',
    )



def journal_index(posts: list[dict[str, object]]) -> str:
    published = [p for p in posts if p.get("status") != "draft"]
    drafts = [p for p in posts if p.get("status") == "draft"]
    if published:
        rows = "".join(entry_row(p, i + 1, "../") for i, p in enumerate(published))
        listing = f'<div class="journal-index">{rows}</div>'
    else:
        listing = '<p class="empty">No posts published yet. Check back for notes from the workbench.</p>'
    if drafts:
        rows = "".join(entry_row(p, i + 1, "../") for i, p in enumerate(drafts))
        listing += (
            '<div class="section-head" style="margin-top:48px"><span class="label">Drafts</span>'
            '<h2>Drafts. Working copies; they may change.</h2></div>'
            f'<div class="journal-index drafts">{rows}</div>'
        )
    body = f"""<section><div class="section-head"><span class="label">Blogs</span><h1>Notes from the workbench.</h1></div>
{listing}</section>"""
    return chrome(
        f"Blogs — {SITE_NAME}", body, prefix="../", active="blogs",
        path="/blogs/", description="Technical essays and build notes on AI systems, software architecture, infrastructure, and independent products.",
    )


def post_page(post: dict[str, object]) -> str:
    status = str(post.get("status", "published"))
    meta_parts = [
        str(post.get("date", "")),
        str(post.get("series", "")),
        "DRAFT" if status == "draft" else "",
        f"{post['minutes']} min read",
    ]
    meta = " / ".join(x for x in meta_parts if x)
    banner = (
        '<p class="draft-banner" role="note" style="border:2px solid currentColor;'
        'padding:10px 14px;margin:0 0 20px;font-weight:700;letter-spacing:.04em">'
        'DRAFT &mdash; a working copy; it may change.</p>'
        if status == "draft" else ""
    )
    body = f"""<section><article class="post">{banner}<span class="label">{esc(meta)}</span>
<h1>{esc(post["title"])}</h1>{markdown(str(post["body"]))}</article>
<a class="back" href="../">&larr; All posts</a></section>"""
    return chrome(
        f"{post['title']} — {SITE_NAME}", body, prefix="../../", active="blogs",
        description=str(post.get("summary") or post["title"]),
        path=f"/blogs/{post['slug']}/",
        robots="noindex,follow" if status == "draft" else "index,follow",
    )

def apps_index(apps: list[dict[str, object]]) -> str:
    enabled = [app for app in apps if app.get("route_enabled") is True]
    cards_list: list[str] = []
    for app in enabled:
        app_store_id = app.get("app_store_id")
        if app_store_id:
            status = "iOS / available"
            summary = "Public privacy, support, and App Store download destinations."
            store_link = (
                f'<a class="resource-link" href="https://apps.apple.com/app/id{esc(app_store_id)}" '
                'rel="external">App Store</a>'
            )
        else:
            status = "iOS / in development"
            summary = (
                "Public pages prepared for App Store Connect. "
                "No public App Store listing is available yet."
            )
            store_link = ""
        cards_list.append(
            f"""<article class="app-card"><span class="label">{esc(status)}</span>
<h2><a href="../products/{esc(app['registry_slug'])}/">{esc(app.get("store_name") or app.get("name"))}</a></h2>
<p>{esc(summary)}</p>
<div class="resource-links"><a class="resource-link" href="{esc(app['slug'])}/privacy/">Privacy policy</a>
<a class="resource-link" href="{esc(app['slug'])}/support/">Support</a>{store_link}</div></article>"""
        )
    cards = "".join(cards_list)
    body = f"""<section><div class="section-head"><span class="label">App Store resources</span>
<h1>Public app URLs.</h1></div>
<p class="directory-lede">Privacy and support destinations for App Store submissions. These are
public web pages, not App Store download links; listings appear only after Apple release.</p>
<div class="app-directory">{cards}</div></section>"""
    structured_data = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": "App Store resources",
        "url": BASE_URL + "/apps/",
        "hasPart": [
            {"@type": "WebPage", "name": str(app.get("store_name") or app.get("name")),
             "url": canonical_url(f"/apps/{app['slug']}/privacy/")}
            for app in enabled if app.get("legal_approved") is True
        ],
    }
    return chrome(
        f"App Store resources — {SITE_NAME}", body, prefix="../", active="apps",
        path="/apps/", description="Privacy and support URLs for iOS apps in the catalogue.",
        structured_data=structured_data,
    )


def app_legal_page(app: dict[str, object], kind: str) -> str:
    name = str(app.get("store_name") or app.get("name"))
    contact = str(app["support_contact"])
    effective_date = app.get("policy_effective_date")
    if effective_date:
        parsed_date = date.fromisoformat(str(effective_date))
        date_label = f"Effective {parsed_date.strftime('%B')} {parsed_date.day}, {parsed_date.year}"
        date_modified = str(effective_date)
    else:
        date_label = f"Draft updated {CANDIDATE_POLICY_DATE_LABEL}"
        date_modified = CANDIDATE_POLICY_DATE_ISO
    if kind == "privacy":
        heading, label = f"{name} privacy policy", "Privacy"
        sections = markdown(str(app["privacy_body"]).replace("{app}", name))
    else:
        heading, label = f"{name} support", "Support"
        sections = markdown(str(app.get("support_body") or DEFAULT_SUPPORT).replace("{app}", name))
    slug = str(app["slug"])
    body = f"""<section><article class="post legal"><span class="label">{esc(label)} / {esc(name)}</span>
<h1>{esc(heading)}</h1><p class="policy-date">{esc(date_label)}</p>{sections}
<h2>Contact</h2><p>Email <a href="mailto:{esc(contact)}">{esc(contact)}</a> for support or privacy questions.</p>
<nav class="resource-links" aria-label="{esc(name)} legal pages">
<a class="resource-link" href="../privacy/">Privacy policy</a>
<a class="resource-link" href="../support/">Support</a>
<a class="resource-link" href="../../">All app URLs</a></nav></article></section>"""
    structured_data = {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "name": heading,
        "url": canonical_url(f"/apps/{slug}/{kind}/"),
        "dateModified": date_modified,
        "isPartOf": {"@type": "WebSite", "name": SITE_NAME, "url": BASE_URL + "/"},
    }
    return chrome(
        f"{heading} — {SITE_NAME}", body, prefix="../../../", active="apps",
        description=f"{label} information for {name}.", path=f"/apps/{slug}/{kind}/",
        fixed_theme="signal",
        robots="index,follow" if app.get("legal_approved") is True else "noindex,follow",
        structured_data=structured_data,
    )

DEFAULT_SUPPORT = """Need help with {app}? Use the email address below.

## Reporting a problem
Include your device model, iOS version, and what you expected to happen. Screenshots help.

## Feature requests
Feature suggestions are welcome. Not every request can be built.

## Protect your privacy
Do not include passwords, payment information, precise location history, private notes, or other sensitive data in a support message.
"""


# --------------------------------------------------------------------------

def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def not_found_page() -> str:
    body = """<section><article class="detail"><span class="label">404 / not found</span>
<h1>Signal lost.</h1><p>The page you requested is not in the public catalogue.</p>
<div class="resource-links"><a class="resource-link" href="/index.html">Browse the catalogue</a>
<a class="resource-link" href="/apps/">App URLs</a></div></article></section>"""
    return chrome(
        f"Page not found — {SITE_NAME}", body, prefix="/", path="/404.html",
        description="The requested page was not found.", fixed_theme="signal",
        robots="noindex,follow",
    )



def private_blogs_page() -> str:
    """Password-gated client-side vault for intentionally unlisted essays.

    The repository contains only an AES-GCM encrypted payload. The password is
    never committed. This is still a static-site access gate rather than
    server-side authentication, so it should not be used for real secrets.
    """
    body = """<section><article class="post"><span class="label">Private / encrypted</span>
<h1>Private writing.</h1>
<div id="private-gate">
<p>This section is intentionally unlisted. Enter the password to decrypt the private article bundle in your browser.</p>
<form id="private-blog-form" style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin:24px 0">
<label for="private-blog-password" class="visually-hidden">Password</label>
<input id="private-blog-password" name="password" type="password" autocomplete="off"
style="min-width:260px;padding:12px 14px;border:1px solid currentColor;background:transparent;color:inherit"
placeholder="Password" required>
<button type="submit" style="padding:12px 16px;border:1px solid currentColor;background:transparent;color:inherit;cursor:pointer">Unlock</button>
</form>
<p id="private-blog-error" role="alert" hidden></p>
</div>
<div id="private-vault" hidden>
<div id="private-blog-index"></div>
<div id="private-blog-reader" hidden>
<a class="back" href="#">&larr; Private index</a>
<span id="private-blog-meta" class="label"></span>
<h2 id="private-blog-title"></h2>
<div id="private-blog-body"></div>
</div>
</div>
</article></section>"""
    extra = """<script>
(function () {
  "use strict";
  var payload = null;
  var encoder = new TextEncoder();
  var decoder = new TextDecoder();

  function bytes(value) {
    var raw = atob(value);
    var out = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i += 1) out[i] = raw.charCodeAt(i);
    return out;
  }

  async function decryptFile(filenames, password) {
    var parts = await Promise.all(filenames.map(function (filename) {
      return fetch(filename, {cache: "no-store"}).then(function (response) {
        if (!response.ok) throw new Error("Encrypted payload is unavailable.");
        return response.text();
      });
    }));
    var encrypted = JSON.parse(parts.join(""));
    var material = await crypto.subtle.importKey(
      "raw", encoder.encode(password), "PBKDF2", false, ["deriveKey"]
    );
    var key = await crypto.subtle.deriveKey(
      {
        name: "PBKDF2",
        salt: bytes(encrypted.salt),
        iterations: encrypted.iterations,
        hash: "SHA-256"
      },
      material,
      {name: "AES-GCM", length: 256},
      false,
      ["decrypt"]
    );
    var clear = await crypto.subtle.decrypt(
      {name: "AES-GCM", iv: bytes(encrypted.iv)},
      key,
      bytes(encrypted.ciphertext)
    );
    return JSON.parse(decoder.decode(clear)).article;
  }

  function renderIndex() {
    var index = document.getElementById("private-blog-index");
    var reader = document.getElementById("private-blog-reader");
    index.hidden = false;
    reader.hidden = true;
    index.innerHTML = '<div class="section-head"><span class="label">Private archive</span><h2>Private articles.</h2></div>';
    var list = document.createElement("div");
    list.className = "journal-index";
    payload.articles.forEach(function (article, position) {
      var link = document.createElement("a");
      link.className = "entry";
      link.href = "#" + article.slug;
      var number = document.createElement("span");
      number.textContent = String(position + 4).padStart(3, "0");
      var title = document.createElement("strong");
      title.textContent = article.title;
      var meta = document.createElement("span");
      meta.textContent = "private";
      link.appendChild(number);
      link.appendChild(title);
      link.appendChild(meta);
      list.appendChild(link);
    });
    index.appendChild(list);
    document.title = "Private writing — priyanshchordia.com";
  }

  function renderArticle(slug) {
    var article = payload.articles.find(function (item) { return item.slug === slug; });
    if (!article) {
      renderIndex();
      return;
    }
    document.getElementById("private-blog-index").hidden = true;
    document.getElementById("private-blog-reader").hidden = false;
    document.getElementById("private-blog-meta").textContent =
      [article.date, article.series, "PRIVATE"].filter(Boolean).join(" / ");
    document.getElementById("private-blog-title").textContent = article.title;
    document.getElementById("private-blog-body").innerHTML = article.html;
    document.title = article.title + " — private";
    window.scrollTo({top: 0, behavior: "instant"});
  }

  function renderRoute() {
    if (!payload) return;
    var slug = decodeURIComponent(window.location.hash.replace(/^#/, ""));
    if (slug) renderArticle(slug);
    else renderIndex();
  }

  var form = document.getElementById("private-blog-form");
  var input = document.getElementById("private-blog-password");
  var error = document.getElementById("private-blog-error");

  form.addEventListener("submit", async function (event) {
    event.preventDefault();
    error.hidden = true;
    try {
      if (!window.crypto || !window.crypto.subtle) {
        throw new Error("This browser does not support the Web Crypto API.");
      }
      var files = [
        ["04.json"],
        ["05.json"],
        ["06.1.part", "06.2.part", "06.3.part"],
        ["07.1.part", "07.2.part", "07.3.part"]
      ];
      var articles = await Promise.all(files.map(function (filenames) {
        return decryptFile(filenames, input.value);
      }));
      payload = {articles: articles};
      input.value = "";
      document.getElementById("private-gate").hidden = true;
      document.getElementById("private-vault").hidden = false;
      renderRoute();
    } catch (reason) {
      error.textContent = "Incorrect password or unavailable encrypted payload.";
      error.hidden = false;
    }
  });

  window.addEventListener("hashchange", renderRoute);
}());
</script>"""
    return chrome(
        f"Private writing — {SITE_NAME}", body, prefix="../../", active="blogs",
        path="/blogs/private/",
        description="Password-protected private writing.",
        robots="noindex,follow",
        extra=extra,
    )


def legacy_blog_redirect(target: str, prefix: str) -> str:
    """Keep old /journal URLs useful while /blogs is canonical."""
    target_json = safe_script_json(target)
    body = f"""<section><article class="detail"><span class="label">Moved</span>
<h1>This post moved to Blogs.</h1>
<p>The canonical writing URL is now under <code>/blogs/</code>.</p>
<div class="resource-links"><a class="resource-link" href="{esc(target)}">Continue to the post</a></div>
</article></section>"""
    return chrome(
        f"Moved — {SITE_NAME}", body, prefix=prefix, active="blogs",
        path=target, description="This writing URL moved to the Blogs section.",
        robots="noindex,follow",
        extra=f"<script>window.location.replace({target_json})</script>",
    )



def sitemap(products: list[dict[str, object]], posts: list[dict[str, object]],
            apps: list[dict[str, object]]) -> str:
    paths = ["/", "/blogs/", "/apps/"]
    paths.extend(f"/products/{product['slug']}/" for product in products)
    paths.extend(
        f"/blogs/{post['slug']}/" for post in posts
        if post.get("status") != "draft"
    )
    for app in apps:
        if app.get("legal_approved") is True:
            paths.extend((f"/apps/{app['slug']}/privacy/", f"/apps/{app['slug']}/support/"))
    urls = "".join(f"<url><loc>{esc(canonical_url(path))}</loc></url>" for path in paths)
    return f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'

def main() -> int:
    global CSS_V, XP_V, APP_THEME_V
    CSS_V = asset_hash(CSS)
    XP_V = asset_hash(EXPERIENCES)
    APP_THEME_V = asset_hash(APP_THEMES_JS)
    products = load_products()
    landing_pages = load_landing_pages(products)
    posts = load_posts()
    apps = load_apps(products)
    enabled_apps = [app for app in apps if app.get("route_enabled") is True]
    apps_by_registry = {str(app["registry_slug"]): app for app in apps}

    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    write(OUT / ".nojekyll", "")
    write(OUT / "styles.css", CSS)
    write(OUT / "experiences.js", EXPERIENCES)
    write(OUT / "app-themes.js", APP_THEMES_JS)
    write(OUT / "waitlist.js", WAITLIST_JS)
    if CUSTOM_DOMAIN:
        # Regenerated every build; site/ is wiped each run, so Pages would
        # otherwise lose the custom domain on the next deploy.
        write(OUT / "CNAME", CUSTOM_DOMAIN + "\n")
    # Drafts are listed on /blogs/ under a Drafts heading (noindex, kept off
    # the home page and the sitemap).
    listed_posts = [post for post in posts if post.get("status") != "draft"]
    write(OUT / "index.html", home(products, listed_posts, apps))
    write(OUT / "blogs" / "index.html", journal_index(posts))
    write(OUT / "blogs" / "private" / "index.html", private_blogs_page())
    for source in sorted(PRIVATE_BLOGS.iterdir()):
        if source.is_file():
            write(OUT / "blogs" / "private" / source.name, source.read_text(encoding="utf-8"))
    write(OUT / "journal" / "index.html", legacy_blog_redirect("/blogs/", "../"))
    write(OUT / "apps" / "index.html", apps_index(apps))
    write(OUT / "404.html", not_found_page())
    write(OUT / "robots.txt", f"User-agent: *\nDisallow: /blogs/private/\nAllow: /\nSitemap: {BASE_URL}/sitemap.xml\n")
    write(OUT / "sitemap.xml", sitemap(products, posts, apps))

    for product in products:
        app = apps_by_registry.get(str(product["slug"]))
        write(
            OUT / "products" / str(product["slug"]) / "index.html",
            product_page(product, landing_pages[str(product["slug"])], app),
        )
    for post in posts:
        write(OUT / "blogs" / str(post["slug"]) / "index.html", post_page(post))
        write(
            OUT / "journal" / str(post["slug"]) / "index.html",
            legacy_blog_redirect(f"/blogs/{post['slug']}/", "../../"),
        )

    for app in enabled_apps:
        base = OUT / "apps" / str(app["slug"])
        write(base / "privacy" / "index.html", app_legal_page(app, "privacy"))
        write(base / "support" / "index.html", app_legal_page(app, "support"))

    if ASSETS.exists():
        for source in ASSETS.rglob("*"):
            if source.is_symlink():
                raise ValueError(f"Asset symlinks are not allowed: {source.relative_to(ASSETS)}")
            if source.is_file():
                destination = OUT / source.relative_to(ASSETS)
                if destination.exists():
                    raise ValueError(
                        f"Asset collides with a generated route: {source.relative_to(ASSETS)}"
                    )
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)

    print(f"generated: catalog + {len(products)} product pages, "
          f"blogs + {len(posts)} posts, {len(enabled_apps)} app store page pairs")
    disabled = [str(app["slug"]) for app in apps if app.get("route_enabled") is not True]
    if disabled:
        print(f"routes withheld: {', '.join(disabled)}")
    pending_review = [str(app["slug"]) for app in enabled_apps if app.get("legal_approved") is not True]
    if pending_review:
        print(f"legal review pending (noindex): {', '.join(pending_review)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
