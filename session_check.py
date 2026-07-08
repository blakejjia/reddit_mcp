"""One-shot session check for the filipmakesthings account.

Does both end-of-session bookkeeping steps in one run:
  1. Score snapshot  -> vault/projects/healthSAASIdea/reddit-karma/scores-snapshot-YYYY-MM-DD.json
  2. Reply check     -> prints NEW replies (diffed against replies-seen.json) for logging

Usage (from code/mcps/reddit_mcp/):
  .venv/bin/python session_check.py

State: replies-seen.json lives next to the snapshots in the vault so it is
git-backed and device-recoverable. Delete it to re-print all replies.
"""

from playwright.sync_api import sync_playwright
from pathlib import Path
from datetime import datetime, timezone
import json
import sys

USERNAME = "filipmakesthings"
SESSION_FILE = Path(__file__).parent / "session.json"
VAULT_DIR = Path.home() / "Documents/AgenticOS/vault/projects/healthSAASIdea/reddit-karma"
SEEN_FILE = VAULT_DIR / "replies-seen.json"
REPLY_SCAN_LIMIT = 20  # how many of our newest comments to scan for replies


def fetch_json(page, url):
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    return json.loads(page.evaluate("() => document.body.innerText"))


def main():
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    seen = set(json.loads(SEEN_FILE.read_text())) if SEEN_FILE.exists() else set()
    first_run = not SEEN_FILE.exists()

    with sync_playwright() as pw:
        # headless=True gets blocked by Reddit's network security wall
        browser = pw.chromium.launch(headless=False)
        ctx = browser.new_context(storage_state=str(SESSION_FILE))
        page = ctx.new_page()

        comments = fetch_json(
            page, f"https://www.reddit.com/user/{USERNAME}/comments.json?limit=50"
        )["data"]["children"]

        # ---- 1. Score snapshot ----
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
        out = VAULT_DIR / f"scores-snapshot-{today}.json"
        out.write_text(json.dumps(snapshot, indent=2))
        print(f"=== SNAPSHOT saved: {out.name} ({len(snapshot)} comments)")
        for s in snapshot[:12]:
            print(f"  [{s['comment_score']:>4}] r/{s['sub']:<22} {s['body_head'][:60]}")

        # ---- 2. Reply check ----
        print(f"\n=== REPLY CHECK (scanning {REPLY_SCAN_LIMIT} newest comments)")
        new_replies = []
        for c in comments[:REPLY_SCAN_LIMIT]:
            d = c["data"]
            try:
                data = fetch_json(
                    page, f"https://www.reddit.com{d['permalink']}.json?context=0"
                )
                my = data[1]["data"]["children"][0]["data"]
                title = data[0]["data"]["children"][0]["data"]["title"][:60]

                def walk(children):
                    for k in children:
                        if k["kind"] != "t1":
                            continue
                        kd = k["data"]
                        if kd["author"] != USERNAME and kd["id"] not in seen:
                            seen.add(kd["id"])
                            ts = datetime.fromtimestamp(
                                kd["created_utc"], tz=timezone.utc
                            ).strftime("%Y-%m-%d %H:%M")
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

        browser.close()

    SEEN_FILE.write_text(json.dumps(sorted(seen), indent=2))

    if first_run:
        print(f"(first run - seeding replies-seen.json; everything below may already be logged)")
    if not new_replies:
        print("No new replies.")
    for r in new_replies:
        print(f"\nNEW REPLY [{r['score']}] {r['author']} ({r['when']}, id {r['id']})")
        print(f"  under our comment {r['our_comment_id']} in r/{r['sub']} on '{r['post']}'")
        print(f"  > {r['body'][:500]}")
    print(
        f"\nNext: log new replies into their NNN-*.md files (Step 5c), "
        f"bot-screen anyone you plan to engage."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
