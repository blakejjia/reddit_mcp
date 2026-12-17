import json
import logging
import os
import re
import uuid
from pathlib import Path
from urllib.parse import quote

from websockets.sync.client import connect

# Handshake URLs contain a local authentication token.
_LOG = logging.Logger("reddit_mcp.daemon")
_LOG.disabled = True
INFO = Path.home() / ".browsermcp" / "daemon.json"


class Bridge:
    socket = tab = None
    serial = 0

    def disconnect(self):
        ws, self.socket, self.tab = self.socket, None, None
        if ws:
            ws.close()

    def connect(self):
        if self.socket:
            return
        try:
            info = json.loads(INFO.read_text(encoding="utf-8"))
            port, token = info["port"], info["token"]
            if type(port) is not int or not 1 <= port <= 65535 or not isinstance(token, str) or not token:
                raise ValueError()
        except (OSError, ValueError, KeyError, TypeError):
            raise RuntimeError("DAEMON_UNAVAILABLE: Start Browser MCP and connect its Chrome extension.") from None
        try:
            self.socket = connect(
                f"ws://127.0.0.1:{port}/client?token={quote(token, safe='')}",
                proxy=None, open_timeout=4, close_timeout=2, logger=_LOG)
            self.socket.send(json.dumps(dict(
                type="hello", protocol=1, version="2.5.0", client={"name": "reddit-mcp"},
                pid=os.getpid(), capabilities=[], extensionIds=[])))
            welcome = json.loads(self.socket.recv(timeout=5))
            if welcome.get("type") != "welcome" or welcome.get("protocol", 1) != 1:
                raise ValueError()
        except Exception:
            self.disconnect()
            raise RuntimeError("DAEMON_HANDSHAKE_FAILED: Check Browser MCP is running and supports client protocol 1.") from None

    def command(self, commands):
        self.connect()
        self.serial += 1
        request = dict(id=self.serial, method="tools/call",
                       params=dict(name="browser", arguments={"commands": commands}))
        try:
            self.socket.send(json.dumps(request))
            response = json.loads(self.socket.recv(timeout=120))
            if response.get("id") != self.serial or "method" in response:
                raise ValueError()
            result = response.get("result", {})
            text = "\n".join(c["text"] for c in result.get("content", []) if c["type"] == "text")
        except Exception:
            self.disconnect()
            raise RuntimeError("DAEMON_DISCONNECTED: command outcome unknown. Check Chrome before retrying.") from None
        if response.get("error"):
            raise RuntimeError(response["error"].get("message", "Browser MCP RPC failed")[:500])
        if result.get("isError") or not text or any(line.startswith("✗") for line in text.splitlines()):
            raise RuntimeError(text[:500] or "Empty Browser MCP response")
        return text

    def close(self):
        try:
            if self.socket and self.tab:
                self.command(f"tab select {self.tab}\ntab close")
        finally:
            self.disconnect()

    def run(self, commands):
        if not self.tab:
            out = self.command("tab new https://www.reddit.com/")
            match = re.search(r"— tab (\d+)", out)
            if not match:
                raise RuntimeError(out[:500])
            self.tab = match[1]
        return self.command(f"tab select {self.tab}\n" + commands)

    def evaluate(self, code, commands=""):
        key = json.dumps("__reddit_" + uuid.uuid4().hex)
        result = self._eval("""
            const raw=JSON.stringify(await (async()=>{""" + code + """})());
            if(raw.length<=7000) return JSON.parse(raw);
            window[""" + key + """]=raw;
            return {chunks:raw.length};
        """, commands)
        if not isinstance(result, dict) or "chunks" not in result:
            return result
        try:
            parts = []
            for start in range(0, result["chunks"], 4000):
                part = self._eval(f"return {{part:window[{key}].slice({start},{start+4000})}};")
                parts.append(part["part"])
            return json.loads("".join(parts).encode("utf-16","surrogatepass").decode("utf-16"))
        finally:
            self._eval(f"delete window[{key}]; return {{}};")

    def _eval(self, code, commands=""):
        js = """async () => {
          if(location.origin!=='https://www.reddit.com') throw Error('Wrong origin');
          if(/^(prove your humanity|you've been blocked)/i.test(document.body.innerText.trim()))
            return {failure:'ACCESS_BLOCKED'};
          return await (async()=>{""" + code + "})();}"
        text = self.run(commands + "eval " + json.dumps(js.replace("\n", " "), ensure_ascii=False))
        for line in text.splitlines():
            if line.startswith(("{", "[")):
                result = json.loads(line)
                if isinstance(result, dict) and result.get("failure"):
                    raise RuntimeError(result["failure"])
                return result
        raise RuntimeError("Browser MCP returned no structured response: " + text[-350:])
