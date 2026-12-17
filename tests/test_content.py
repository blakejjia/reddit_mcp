import unittest
from unittest.mock import patch

from reddit_mcp.browser import Browser, clean


class ContentTests(unittest.TestCase):
    def test_exact_comment(self):
        browser = Browser()
        row = {"id": "c1", "body": "    code\n", "permalink": "/comments/p1/title/c1/"}
        tree = {"data": {"children": [{"kind": "t1", "data": row}]}}
        args = dict(action="get_comment", post_id="p1", comment_id="c1")
        with patch.object(browser, "fetch", return_value=[{}, tree]):
            rows, _ = browser.read(args)
            self.assertEqual(rows[0]["body"], "    code")
            self.assertEqual(rows[0]["content_kind"], "full")
            with self.assertRaises(ValueError):
                browser.read(dict(args, comment_id="other"))

    def test_feed_metadata(self):
        browser = Browser()
        card = dict(post="https://www.reddit.com/r/Python/comments/abc/title/",
                    title="Test", body="", score=7)
        with patch.object(browser, "evaluate", return_value=[card]):
            rows, meta = browser.read(dict(action="get_feed", ui=True, limit=1))
        self.assertFalse(meta["complete"])
        self.assertEqual(rows[0]["content_kind"], "metadata")
        self.assertEqual(rows[0]["post_id"], "abc")
        self.assertEqual(clean(dict(id="abc", permalink="/comments/abc/", title="Test"), "t3")["post_id"], "abc")
