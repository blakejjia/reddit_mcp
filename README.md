# reddit-mcp

MCP server for **posting comments on Reddit** through a saved browser session (Playwright + stealth). Write-only by design.

It deliberately has no read tools. Reading Reddit (listings, search, post threads) works better through Reddit's public `.json` endpoints fetched with your own tooling - an MCP round-trip adds nothing there, and Reddit's API/edge behavior makes authenticated reads brittle. This server does the one thing that genuinely needs a real logged-in browser: submitting a comment that sticks.

---

## Prerequisites

- Python 3.11+
- A Reddit account

---

## 1. Install

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/python -m playwright install chromium
```

---

## 2. Save a browser session

```bash
.venv/bin/reddit-mcp-setup
```

A Chromium window opens on reddit.com/login. Log in, then press Enter in the terminal. The session is saved to `session.json` in the repo root (gitignored). Sessions typically stay valid for 30-90 days; re-run this command when `pw_check_session` reports invalid.

---

## 3. Configure your AI tool

### Claude Code

```bash
claude mcp add --scope user reddit /path/to/reddit_mcp/.venv/bin/reddit-mcp
```

### Generic stdio config (Qwen Code, Cursor, etc.)

```json
{
  "mcpServers": {
    "reddit": {
      "command": "/path/to/reddit_mcp/.venv/bin/reddit-mcp"
    }
  }
}
```

---

## Available tools

| Tool                | Description                                                                  |
| ------------------- | ---------------------------------------------------------------------------- |
| `pw_submit_comment` | Post a top-level comment on a post. Takes the full post URL + comment text. |
| `pw_check_session`  | Check whether the saved browser session is still valid.                      |

Both tools drive a real (headed) Chromium window with the saved session, so they behave like a human commenting - no API keys, no OAuth app.

---

## HTTP transport (Docker)

The server speaks stdio by default. Set `MCP_TRANSPORT=streamable-http` (plus `MCP_HOST` / `MCP_PORT`, default port 8200) to run it as an HTTP MCP server; the included Dockerfile does this under `xvfb-run`.

---

## Notes

- Nested replies (replying to a comment rather than a post) are out of scope for the tool surface; use Reddit's classic `POST /api/comment` endpoint with the session's cookies and modhash if you need that.
- One account per server instance (the session file is the identity).

---

## License

MIT
