import json
import unittest
from unittest.mock import patch

from reddit_mcp.bridge import Bridge


@patch("reddit_mcp.bridge.connect")
@patch("reddit_mcp.bridge.INFO")
class DaemonTests(unittest.TestCase):
    def setUp(self):
        self.bridge = Bridge()
        self.addCleanup(self.bridge.disconnect)

    def test_missing(self, info, connect):
        info.read_text.side_effect = FileNotFoundError()
        with self.assertRaisesRegex(RuntimeError, "DAEMON_UNAVAILABLE"):
            self.bridge.command("get title")
        connect.assert_not_called()

    def test_reuse(self, info, connect):
        info.read_text.return_value = '{"port":9010,"token":"test"}'
        ws = connect.return_value
        ws.recv.side_effect = ['{"type":"welcome"}'] + [
            json.dumps(dict(id=i, result=dict(content=[dict(type="text", text="ok")])))
            for i in (1, 2)]
        for _ in range(2):
            self.assertEqual(self.bridge.command("get title"), "ok")
        connect.assert_called_once()
        self.assertIsNone(connect.call_args.kwargs["proxy"])
        self.assertEqual(json.loads(ws.send.call_args.args[0])["method"], "tools/call")

    def test_no_replay(self, info, connect):
        info.read_text.return_value = '{"port":9010,"token":"test"}'
        ws = connect.return_value
        ws.recv.side_effect = ['{"type":"welcome"}', TimeoutError()]
        with self.assertRaisesRegex(RuntimeError, "DAEMON_DISCONNECTED"):
            self.bridge.command("get title")
        self.assertEqual(ws.send.call_count, 2)
        self.assertIsNone(self.bridge.socket)

    def test_wrong_protocol(self, info, connect):
        info.read_text.return_value = '{"port":9010,"token":"test"}'
        connect.return_value.recv.return_value = '{"type":"welcome","protocol":2}'
        with self.assertRaisesRegex(RuntimeError, "DAEMON_HANDSHAKE_FAILED"):
            self.bridge.command("get title")
        self.assertIsNone(self.bridge.socket)
