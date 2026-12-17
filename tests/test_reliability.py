import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from reddit_mcp.bridge import paced, RateLimited, retry_seconds
from reddit_mcp.browser import Browser, draft
from reddit_mcp.engine import Engine


class Reliability(unittest.TestCase):
    def test_bad_card_does_not_end_search(self):
        def card(sub, pid):
            return dict(post=f"https://www.reddit.com/r/{sub}/comments/{pid}/title/", body="")
        cards = [card("uwaterloo","one"), "bad", {}, card("other","two"), card("uwaterloo","three")]
        with patch.object(Browser, "evaluate", return_value=cards) as evaluate:
            rows, meta = Browser().read(dict(action="search_posts", query="math", subreddit="uwaterloo", limit=2))
        self.assertEqual([r["id"] for r in rows], ["one", "three"])
        self.assertEqual(meta["skipped"], 2)
        self.assertIn("subreddit%3Auwaterloo", evaluate.call_args.args[1])

    def test_command_result_after_scroll(self):
        b = Browser()
        b.tab = "1"
        with patch.object(b, "command", return_value='[null]\n✓ eval\n[{"body":"ok"}]\nPage: reddit'):
            self.assertEqual(b._eval("return []"), [{"body": "ok"}])

    def test_pacing_and_cooldown(self):
        with tempfile.TemporaryDirectory() as tmp, patch("reddit_mcp.bridge.PACE", Path(tmp)/"lock"), \
                patch("reddit_mcp.bridge.time.time", return_value=100), patch("reddit_mcp.bridge.time.sleep") as sleep:
            with paced():
                pass
            with self.assertRaises(RateLimited), paced():
                sleep.assert_called_with(3)
                raise RateLimited(480)
            with self.assertRaises(RateLimited) as caught, paced():
                self.fail("should never reach browser")
            self.assertEqual(caught.exception.seconds, 480)
        self.assertEqual(retry_seconds("try again in 8 minutes"), 480)
        self.assertEqual(retry_seconds("1 min 10 seconds"), 70)
        self.assertEqual(retry_seconds("90"), 90)
        self.assertIsNone(retry_seconds("take a break"))

    def test_partial_limit_stops_chain(self):
        e = Engine(":memory:")
        self.addCleanup(e.close)
        page = dict(data=dict(children=[dict(kind="t3", data=dict(
            id="abc", title="title", permalink="/comments/abc/"))], after="token"))
        with patch.object(Browser, "fetch", side_effect=[page, RateLimited(90)]) as fetch:
            r = e.execute([dict(action="get_feed", on_error="continue"), dict(action="get_feed")])
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(len(r["steps"]), 1)
        step = r["steps"][0]
        self.assertEqual(step["retry_after_seconds"], 90)
        self.assertEqual(step["count"], 1)
        self.assertEqual(step["status"], "partial")

    def test_posted_permalink_and_uncertain_submission(self):
        data = draft(dict(action="comment", body="example", post_id="abc"))
        link = "/r/uwaterloo/comments/abc/comment/xyz/"
        before = dict(url=data["url"], comments=[])
        after = dict(url=data["url"], comments=[dict(id="", permalink=link, matches=True)])
        with patch.object(Browser, "evaluate", side_effect=[before, before, after]) as evaluate:
            result = Browser().publish(data)
            self.assertIn(":visible", evaluate.call_args_list[1].args[1])
            self.assertEqual(result["id"], "xyz")
            self.assertTrue(result["permalink"].endswith(link))
        with patch.object(Browser, "evaluate", side_effect=[after, after, after]) as evaluate:
            with self.assertRaisesRegex(RuntimeError, "SUBMISSION_UNKNOWN"):
                Browser().publish(data)
            self.assertEqual(evaluate.call_count, 3)
        with patch.object(Browser, "evaluate", side_effect=[before, before, RateLimited(480)]):
            with self.assertRaises(RateLimited):
                Browser().publish(data)
