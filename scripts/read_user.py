"""Profile a Reddit account: age, karma, bio, newest posts and comments.

Usage: python scripts/read_user.py <username>
"""

import sys
import time

from _browser import fetch_json, reddit_page

if len(sys.argv) < 2:
    sys.exit(__doc__)
USER = sys.argv[1]


def age_days(created):
    return round((time.time() - created) / 86400, 1) if created else "?"


with reddit_page() as page:
    about = fetch_json(page, f"https://www.reddit.com/user/{USER}/about.json").get("data", {})
    print("=== ABOUT ===")
    print("name:", about.get("name"))
    print("age_days:", age_days(about.get("created_utc")))
    print("link_karma:", about.get("link_karma"), "comment_karma:", about.get("comment_karma"))
    print("verified:", about.get("verified"))
    sub = about.get("subreddit") or {}
    print("bio:", sub.get("public_description"))
    print("profile_title:", sub.get("title"))

    for kind in ["submitted", "comments"]:
        print(f"\n=== {kind.upper()} (newest) ===")
        d = fetch_json(page, f"https://www.reddit.com/user/{USER}/{kind}.json?limit=50&sort=new")
        children = d.get("data", {}).get("children", [])
        print(f"count returned: {len(children)}")
        for c in children:
            x = c["data"]
            age = age_days(x.get("created_utc"))
            if kind == "submitted":
                print(f"  [{age}d] r/{x.get('subreddit')} s{x.get('score')} c{x.get('num_comments')} | {x.get('title')[:90]}")
                if x.get("selftext"):
                    print(f"       body: {x.get('selftext', '')[:200]}")
            else:
                print(f"  [{age}d] r/{x.get('subreddit')} s{x.get('score')} | {x.get('body', '')[:220]}")
