import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from reddit_mcp.engine import Engine
from reddit_mcp.browser import Browser


class Workflow(unittest.TestCase):
    def test_local(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "cache.db"
            engine = Engine(path)
            key = engine.save("test", [{"score": x} for x in [4, 2, 5]], True)
            engine.close()
            engine = Engine(path)
            self.addCleanup(engine.close)
            result = engine.execute([
                dict(action="filter", where={"score": {"gte": 4}}, **{"from": key}),
                dict(action="sort", by="score")
            ], {"preview": 1, "format": "compact"})
            last = result["steps"][-1]
            self.assertEqual(last["data"]["rows"], [[5]])
            self.assertTrue(last["truncated"])
            self.assertEqual(engine.dataset(last["dataset_id"], 1)["data"], [{"score": 4}])
            engine.close()
            self.doCleanups()

    def test_writes(self):
        engine = Engine(":memory:")
        self.addCleanup(engine.close)
        a = dict(action="comment", body="test", post_id="abc")
        with patch.object(Browser, "publish", return_value={"status": "posted"}) as publish:
            self.assertEqual(engine.execute([a])["steps"][0]["data"][0]["status"], "preview")
            self.assertFalse(engine.execute([dict(a,url="https://example.com/comments/a/")])["success"])
            with self.assertRaises(ValueError):
                engine.execute([dict(a, mode="execute", foreach="$posts.items")])
            publish.assert_not_called()
            engine.execute([dict(a, mode="execute")])
            publish.assert_called_once()

    def test_chunks(self):
        with patch.object(Browser, "_eval", side_effect=[
                {"chunks": 4001}, {"part": '{"k":' }, {"part": '42}'}, {}]) as call:
            self.assertEqual(Browser().evaluate("return {}"), {"k": 42})
            self.assertIn("delete window", call.call_args.args[0])


class Protocol(unittest.IsolatedAsyncioTestCase):
    async def test_stdio(self):
        params = StdioServerParameters(command=sys.executable,
            args=["-c", "from reddit_mcp.server import main;main()"],
            env={"REDDIT_DB": ":memory:"})
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            self.assertEqual({t.name for t in (await client.list_tools()).tools},
                             {"reddit_execute", "reddit_help", "reddit_dataset"})
            result = await client.call_tool("reddit_execute", {"actions": [
                dict(action="create_post", subreddit="test", title="Test", body="hello")]})
            self.assertIsNotNone(result.structuredContent, result.content); key = result.structuredContent["steps"][0]["dataset_id"]
            rows = await client.call_tool("reddit_dataset", {"dataset_id": key})
            self.assertEqual(rows.structuredContent["data"][0]["status"], "preview")
