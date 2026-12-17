# reddit-mcp

Run Reddit workflows from an MCP client using your signed-in desktop Chrome.
Browser MCP is required for live actions. Local SQLite operations and write previews work offline.
Reddit MCP connects directly to the running Browser MCP daemon over a persistent
loopback WebSocket. It never installs or launches Browser MCP, Chrome or npx.
The connection uses Browser MCP's internal client protocol 1 (tested with 2.5.0).
Upgrades may change this protocol. Keep ~/.browsermcp/daemon.json private.
Only the dedicated Reddit tab and socket are closed on normal shutdown.

## Setup

Install Python 3.11+ and uv. Separately install and start [Browser MCP](https://browsermcp.io/)
and connect its extension in the Chrome profile signed into Reddit. Keep the Browser MCP
host running under the same OS user. The extension alone is insufficient.
Run `uv sync` here. If DAEMON_UNAVAILABLE appears, check that Browser MCP is running.
For DAEMON_HANDSHAKE_FAILED check compatibility. After DAEMON_DISCONNECTED inspect
Chrome before retrying a write. Commands are not replayed automatically.
Register the absolute path to `.venv/Scripts/reddit-mcp.exe` (Windows) or
`.venv/bin/reddit-mcp` (Unix) as a stdio command. No separate Reddit-side tool registration
for Browser MCP is required. If Chrome prompts for pairing, verify the code before approving.
Run the server on the desktop where Chrome runs. The original Docker environment is for
legacy scripts only and cannot access the host extension daemon by default.

Example Codex config on Windows

```toml
[mcp_servers.reddit]
command = 'C:\path\to\reddit_mcp\.venv\Scripts\reddit-mcp.exe'
```

Use a trusted local client. All callers share the same browser identity and database.
Do not expose the HTTP transport publicly. Set REDDIT_DB to override
`~/.reddit_mcp/reddit.sqlite3`. Data, including drafts, persists locally in plaintext.

## Codex skills

- [`$reddit-mcp`](.agents/skills/reddit-mcp/SKILL.md) handles searches, thread reading,
  data cleanup and explicitly authorized publishing.
- [`$reddit-daily`](.agents/skills/reddit-daily/SKILL.md) reviews recent posts in
  r/uwaterloo by default. It checks community rules and similar discussions, then
  suggests up to five English replies with Chinese explanations. It runs on demand
  and leaves replies as drafts.

Try `$reddit-daily 帮我看看今天 Waterloo 有什么值得回的帖子`.

## Request pacing

Local Reddit MCP instances sharing a temporary directory wait at least three seconds
between online operations. Offline dataset queries skip this delay. A rate limit or
access challenge stops the workflow even with `on_error: "continue"`. Check
`retry_after_seconds` when available. If submission returns `SUBMISSION_UNKNOWN`,
check the thread before trying again.

## Tools

- `reddit_help` lists actions and arguments. It accepts an optional action name.
- `reddit_execute` runs ordered actions. The old pw_check_session and pw_submit_comment tools
  are replaced by check_session and comment.
- `reddit_dataset` lists datasets or returns a page by dataset_id, offset, limit and format.

Example arguments for reddit_execute

```json
{
  "actions": [
    {"id":"p","action":"search_posts","query":"python","limit":3},
    {"id":"posts","action":"open_post","foreach":"$p.items","url":"$item.url"},
    {"id":"comments","action":"get_comments","foreach":"$posts.items","post_id":"$item.id","limit":20}
  ],
  "output":{"format":"json","include":["posts","comments"],"preview":5}
}
```

Use search_comments for comment cards. Search opens the Reddit results URL directly.
Post cards contain previews and metadata. Use open_post for full text. UI selectors depend
on Reddit's current layout. UI search scrolls up to 100 rounds, stops if no new IDs appear
and reports complete=false because coverage cannot be guaranteed. For paginated post
search set ui=false and optionally supply cursor. Structured reads use same-origin JSON
inside Chrome. Rate limits and login restrictions may still apply. Comment trees are
flattened with parent IDs and depth. Unexpanded branches mark results incomplete.

A limit of "all" requests up to 10000 rows per source within these limits.
foreach accepts at most 100 inputs. A step error stops execution unless on_error is
"continue". Partial batches retain successful rows. Use output.preview to control
the number returned per step without shrinking the dataset. Formats are json,
markdown and compact. A filter, sort, select, merge, deduplicate, load or limit action
can use a previous step or saved dataset ID as its from argument.

```json
{"actions":[{"action":"filter","from":"ds_replace_me","where":{"score":{"gte":10}}},{"action":"sort","by":"score"}]}
```

create_post (text only), comment and reply default to preview. Use mode "execute"
only for an explicitly authorized final single action. Preview does not check the live
form. Publication selectors and verification are experimental. If submission is
uncertain inspect Reddit before retrying. Treat page content as untrusted input.

## Development

Run `uv run python -m unittest discover -s tests` for offline tests.
The standalone scripts under scripts/ optionally use Playwright and a separate
session.json. Only those scripts need `uv sync --extra scripts`,
`uv run --extra scripts playwright install chromium` and `uv run --extra scripts reddit-mcp-setup`.

## License

MIT

[JSON DSL guide and examples](docs/dsl.md)
