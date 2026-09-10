# reddit-mcp

MCP server for **posting comments on Reddit** through a saved browser session (Playwright + stealth), plus a set of **read scripts** that drive the same session against Reddit's public `.json` endpoints.

The MCP surface is write-only by design. Reading Reddit (threads, users, listings) does not need an MCP round-trip, and authenticated reads through the API are brittle; it needs a real logged-in browser window, which is exactly what the scripts in `scripts/` open. The server does the one thing that genuinely needs that browser inside an agent loop: submitting a comment that sticks.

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

## Reading Reddit (`scripts/`)

Every script opens a headed Chromium window with `session.json` (Reddit blocks headless) and reads the public `.json` endpoints. Run them from the repo root with the venv Python.

| Script | What it does |
| ------ | ------------ |
| `scripts/read_thread.py sub:post_id ...` | A post with its top-level comments. |
| `scripts/read_comment.py <comment permalink> ...` | One comment and its full reply tree, with comment ids for replying. |
| `scripts/read_user.py <username>` | Account age, karma, bio, newest posts and comments. |
| `scripts/sub_new.py sub [sub ...] [--max-age-min N --min-score N --max-score N --max-comments N]` | Newest posts across subreddits as JSON lines, optionally filtered to fresh, uncrowded threads. |
| `scripts/session_check.py <username> [--state-dir DIR]` | End-of-session bookkeeping: a score snapshot of your newest comments and a diff of new replies to them. |

Example:

```bash
.venv/bin/python scripts/sub_new.py python learnprogramming --max-age-min 90 --max-comments 10
.venv/bin/python scripts/read_thread.py python:1abc2de
.venv/bin/python scripts/session_check.py your_username --state-dir ~/reddit-state
```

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
