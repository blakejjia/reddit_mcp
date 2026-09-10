"""Print a post and its top-level comments.

Usage: python scripts/read_thread.py sub:post_id [sub:post_id ...]
"""

import sys

from _browser import fetch_json, reddit_page

TARGETS = [a.split(":", 1) for a in sys.argv[1:]]
if not TARGETS:
    sys.exit(__doc__)


def read(page, sub, pid):
    data = fetch_json(page, f"https://www.reddit.com/r/{sub}/comments/{pid}/.json?limit=30")
    post = data[0]["data"]["children"][0]["data"]
    print("=" * 80)
    print(f"r/{sub}  score={post['score']}  comments={post['num_comments']}")
    print("TITLE:", post["title"])
    print("BODY:", post.get("selftext", ""))
    print("-- COMMENTS --")
    for c in data[1]["data"]["children"]:
        d = c.get("data", {})
        if d.get("body"):
            print(f"  [{d.get('score')}] u/{d.get('author')}: {d.get('body')[:600]}")


with reddit_page() as page:
    for sub, pid in TARGETS:
        try:
            read(page, sub, pid)
        except Exception as e:
            print(f"ERR {sub}/{pid}: {e}")
