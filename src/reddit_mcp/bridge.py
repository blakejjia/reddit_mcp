import json
import logging
import os
import re
import uuid
import math
import time
import sqlite3
import tempfile
from contextlib import contextmanager, closing
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote

from websockets.sync.client import connect

# Handshake URLs contain a local authentication token.
_LOG = logging.Logger("reddit_mcp.daemon")
_LOG.disabled = True
INFO = Path.home() / ".browsermcp" / "daemon.json"
PACE = Path(tempfile.gettempdir()) / "reddit-mcp-pace.sqlite3"


class RateLimited(RuntimeError):
    def __init__(self, seconds=None):
        self.seconds = seconds
        super().__init__("RATE_LIMITED")


def retry_seconds(value):
    if not value:
        return None
    value = str(value).lower()
    if value.isdecimal():
        return int(value)
    units = {"h": 3600, "m": 60, "s": 1, "小": 3600, "分": 60, "秒": 1}
    matches = re.findall(r"(\d+)\s*(hours?|hrs?|minutes?|mins?|seconds?|secs?|h|m|s|小时|分钟|秒)", value)
    if matches:
        return sum(int(n)*units[u[0]] for n,u in matches)
    try:
        return max(0, math.ceil(parsedate_to_datetime(value).timestamp()-time.time()))
    except (ValueError, TypeError, OverflowError):
        return None


@contextmanager
def paced():
    # Serialize cooperating local servers, without storing accounts or browsing data.
    with closing(sqlite3.connect(PACE, timeout=150)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS gate(id INTEGER PRIMARY KEY, ready REAL, cooldown REAL)")
        db.execute("BEGIN IMMEDIATE")
        ready, cooldown = db.execute("SELECT ready,cooldown FROM gate WHERE id=1").fetchone() or (0,0)
        if cooldown > time.time():
            raise RateLimited(math.ceil(cooldown-time.time()))
        time.sleep(max(0, min(3, ready-time.time())))
        try:
            yield
        except RateLimited as exc:
            cooldown = time.time() + (exc.seconds or 0)
            raise
        finally:
            db.execute("INSERT OR REPLACE INTO gate VALUES(1,?,?)", (time.time()+3, cooldown))
            db.commit()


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

    def ensure_tab(self):
        if not self.tab:
            with paced():
                out = self.command("tab new https://www.reddit.com/")
            match = re.search(r"— tab (\d+)", out)
            if not match:
                raise RuntimeError(out[:500])
            self.tab = match[1]

    def evaluate(self, code, commands="", *, online=False):
        if online or commands:
            self.ensure_tab()
            with paced():
                return self._evaluate(code, commands)
        return self._evaluate(code, commands)

    def _evaluate(self, code, commands):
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
        self.ensure_tab()
        text = self.command(f"tab select {self.tab}\n" + commands + "eval " + json.dumps(js.replace("\n", " "), ensure_ascii=False))
        for line in reversed(text.split("\n")):
            if line.startswith(("{", "[")):
                result = json.loads(line)
                if isinstance(result, dict) and result.get("failure"):
                    if result["failure"] == "RATE_LIMITED":
                        raise RateLimited(retry_seconds(result.get("retry")))
                    raise RuntimeError(result["failure"])
                return result
        raise RuntimeError("Browser MCP returned no structured response: " + text[-350:])
