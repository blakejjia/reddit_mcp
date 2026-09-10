"""List the newest posts in one or more subreddits as JSON lines.

Usage: python scripts/sub_new.py sub [sub ...] [--max-age-min N] [--min-score N] [--max-score N] [--max-comments N]
Filters are optional; with none set every post is printed. Useful for finding
fresh threads worth reading or replying to before they are crowded.
"""

import argparse
import json
import time

from _browser import fetch_json, reddit_page

ap = argparse.ArgumentParser()
ap.add_argument("subs", nargs="+")
ap.add_argument("--max-age-min", type=float)
ap.add_argument("--min-score", type=int)
ap.add_argument("--max-score", type=int)
ap.add_argument("--max-comments", type=int)
args = ap.parse_args()


def fetch_posts(page, sub):
    data = fetch_json(page, f"https://www.reddit.com/r/{sub}/new.json?limit=25")
    for item in data["data"]["children"]:
        d = item["data"]
        yield {
            "sub": sub,
            "title": d["title"],
            "url": "https://www.reddit.com" + d["permalink"],
            "id": d["id"],
            "age_min": round((time.time() - d["created_utc"]) / 60, 1),
            "score": d["score"],
            "comments": d["num_comments"],
            "is_self": d.get("is_self", False),
            "body": (d.get("selftext", "") or "")[:200],
        }


def keep(p):
    if args.max_age_min is not None and p["age_min"] > args.max_age_min:
        return False
    if args.min_score is not None and p["score"] < args.min_score:
        return False
    if args.max_score is not None and p["score"] > args.max_score:
        return False
    if args.max_comments is not None and p["comments"] >= args.max_comments:
        return False
    return True


with reddit_page() as page:
    posts = []
    for sub in args.subs:
        try:
            posts.extend(fetch_posts(page, sub))
        except Exception as e:
            print(f"ERR {sub}: {e}")
        time.sleep(1)
    good = sorted((p for p in posts if keep(p)), key=lambda p: p["age_min"])
    print(f"=== {len(good)} posts (of {len(posts)}) ===")
    for p in good:
        print(json.dumps(p))
