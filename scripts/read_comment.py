"""Print a comment and its full reply tree.

Usage: python scripts/read_comment.py <comment permalink> [...]
The permalink is the one Reddit shows for a single comment (contains /comment/<id>/).
"""

import sys

from _browser import fetch_json, reddit_page

TARGETS = sys.argv[1:]
if not TARGETS:
    sys.exit(__doc__)


def walk(node, depth=0):
    d = node.get("data", {})
    if d.get("body") is not None:
        print(f"{'  ' * depth}[{d.get('score')}] u/{d.get('author')} (id {d.get('name')}): {d.get('body')[:800]}")
    kids = d.get("replies")
    if isinstance(kids, dict):
        for c in kids["data"]["children"]:
            walk(c, depth + 1)


with reddit_page() as page:
    for url in TARGETS:
        j = url if url.endswith(".json") else url.split("?")[0].rstrip("/") + "/.json"
        print("=" * 80)
        print("URL:", j)
        try:
            data = fetch_json(page, j)
        except Exception as e:
            print("parse err", e)
            continue
        for listing in data:
            for c in listing["data"]["children"]:
                walk(c)
