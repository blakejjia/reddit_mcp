"""End-of-session bookkeeping for the account behind session.json.

  1. Score snapshot of your newest comments and their posts -> <state-dir>/scores-snapshot-YYYY-MM-DD.json
  2. Reply check: prints replies to your comments that were not seen before (diffed against <state-dir>/replies-seen.json)

Usage: python scripts/session_check.py <username> [--state-dir DIR] [--scan N]
Delete replies-seen.json to re-print every reply.
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from _browser import fetch_json, reddit_page

ap = argparse.ArgumentParser()
ap.add_argument("username")
ap.add_argument("--state-dir", default="state")
ap.add_argument("--scan", type=int, default=20, help="how many of your newest comments to scan for replies")
args = ap.parse_args()

USERNAME = args.username
STATE_DIR = Path(args.state_dir)
STATE_DIR.mkdir(parents=True, exist_ok=True)
SEEN_FILE = STATE_DIR / "replies-seen.json"


def main():
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    seen = set(json.loads(SEEN_FILE.read_text())) if SEEN_FILE.exists() else set()
    first_run = not SEEN_FILE.exists()

    with reddit_page() as page:
        comments = fetch_json(page, f"https://www.reddit.com/user/{USERNAME}/comments.json?limit=50")["data"]["children"]

        parent_ids = ",".join({c["data"]["link_id"] for c in comments})
        post_map = {}
        try:
            info = fetch_json(page, f"https://www.reddit.com/api/info.json?id={parent_ids}")
            post_map = {
                d["data"]["name"]: {
                    "post_score": d["data"]["score"],
                    "post_comments": d["data"]["num_comments"],
                    "post_title": d["data"]["title"][:80],
                }
                for d in info["data"]["children"]
            }
        except Exception as e:
            print(f"WARN: post-stats batch fetch failed ({e}); snapshot has comment scores only")

        snapshot = [
            {
                "comment_id": c["data"]["id"],
                "comment_score": c["data"]["score"],
                "sub": c["data"]["subreddit"],
                "post_id": c["data"]["link_id"],
                "body_head": c["data"]["body"][:80],
                **post_map.get(c["data"]["link_id"], {}),
            }
            for c in comments
        ]
        out = STATE_DIR / f"scores-snapshot-{today}.json"
        out.write_text(json.dumps(snapshot, indent=2))
        print(f"=== SNAPSHOT saved: {out} ({len(snapshot)} comments)")
        for s in snapshot[:12]:
            print(f"  [{s['comment_score']:>4}] r/{s['sub']:<22} {s['body_head'][:60]}")

        print(f"\n=== REPLY CHECK (scanning {args.scan} newest comments)")
        new_replies = []
        for c in comments[: args.scan]:
            d = c["data"]
            try:
                data = fetch_json(page, f"https://www.reddit.com{d['permalink']}.json?context=0")
                my = data[1]["data"]["children"][0]["data"]
                title = data[0]["data"]["children"][0]["data"]["title"][:60]

                def walk(children):
                    for k in children:
                        if k["kind"] != "t1":
                            continue
                        kd = k["data"]
                        if kd["author"] != USERNAME and kd["id"] not in seen:
                            seen.add(kd["id"])
                            ts = datetime.fromtimestamp(kd["created_utc"], tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
                            new_replies.append(
                                {
                                    "id": kd["id"],
                                    "author": kd["author"],
                                    "score": kd["score"],
                                    "when": ts,
                                    "sub": my["subreddit"],
                                    "post": title,
                                    "our_comment_id": my["id"],
                                    "body": kd["body"],
                                }
                            )
                        if kd.get("replies") and isinstance(kd["replies"], dict):
                            walk(kd["replies"]["data"]["children"])

                replies = my.get("replies")
                if replies and isinstance(replies, dict):
                    walk(replies["data"]["children"])
            except Exception as e:
                print(f"  WARN: reply fetch failed for {d['permalink'][:50]} ({e})")

    SEEN_FILE.write_text(json.dumps(sorted(seen), indent=2))

    if first_run:
        print("(first run - seeding replies-seen.json; everything below may already be known)")
    if not new_replies:
        print("No new replies.")
    for r in new_replies:
        print(f"\nNEW REPLY [{r['score']}] {r['author']} ({r['when']}, id {r['id']})")
        print(f"  under your comment {r['our_comment_id']} in r/{r['sub']} on '{r['post']}'")
        print(f"  > {r['body'][:500]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
