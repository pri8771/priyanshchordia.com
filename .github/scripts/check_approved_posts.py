#!/usr/bin/env python3
"""Required check: a pull request that would make a blog post public must be a clean,
publish-only change. Approval is the owner merging the pull request.

For every content/posts/<slug>.md added, changed or renamed by the PR whose new text is
not status "draft", this check requires:
  1. the PR is not a draft pull request (a draft PR means "not ready");
  2. the PR changes nothing outside content/posts/, so a post cannot ride in with code;
  3. the post names its slug (equal to the file name), title, date and summary;
  4. the post says status "published" explicitly (the generator treats a missing status
     as published, so a missing line must never be enough);
  5. the post no longer carries the "DRAFT. Not yet published" banner.

Drafts are never blocked. Nothing here can prove who merges: that is the job of the
branch protection on main (pull request required, this check required, no bypass).

Usage: check_approved_posts.py BASE_SHA HEAD_SHA   (env PR_DRAFT=true when the PR is a draft)
Exit 1 = block.
"""
import os
import re
import subprocess
import sys

DRAFT = re.compile(r'^status:\s*"?draft"?\s*$', re.M)
PUBLISHED = re.compile(r'^status:\s*"?published"?\s*$', re.M)
BANNER = re.compile(r"\*\*DRAFT\.\*\*|Not yet published", re.I)


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def front_matter(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    return m.group(1) if m else ""


def is_post(path):
    name = os.path.basename(path)
    return path.startswith("content/posts/") and name.endswith(".md") and name != "README.md"


def main(base, head, pr_is_draft=False):
    changed = git("diff", "--name-only", "--diff-filter=AMR", f"{base}...{head}").split("\n")
    changed = [p for p in changed if p]
    live, problems = [], []
    for path in changed:
        if not is_post(path):
            continue
        text = git("show", f"{head}:{path}")
        fm = front_matter(text)
        if DRAFT.search(fm):
            print(f"ok   {path}: still a draft")
            continue
        live.append(path)
        slug = os.path.basename(path)[:-3]
        if not re.search(rf'^slug:\s*"?{re.escape(slug)}"?\s*$', fm, re.M):
            problems.append(f"{path}: slug in the front matter must be {slug}")
        for key in ("title", "date", "summary"):
            if not re.search(rf"^{key}:\s*\S", fm, re.M):
                problems.append(f"{path}: front matter has no {key}")
        if not PUBLISHED.search(fm):
            problems.append(f'{path}: add the line  status: "published"  (a missing status is not enough)')
        if BANNER.search(text):
            problems.append(f"{path}: still carries the DRAFT / 'Not yet published' banner")
    if live:
        if pr_is_draft:
            problems.append("this is a draft pull request; mark it ready only when the text is final")
        others = [p for p in changed if not p.startswith("content/posts/")]
        if others:
            problems.append("a pull request that publishes a post may change only content/posts/; also changed: "
                            + ", ".join(others))
    for p in problems:
        print("FAIL", p)
    if problems:
        print("Blocked: fix the above. The owner approves a post by merging its pull request.")
        return 1
    for p in live:
        print(f"ok   {p}: publish-only change, goes live when the owner merges")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2], os.environ.get("PR_DRAFT", "").lower() == "true"))
