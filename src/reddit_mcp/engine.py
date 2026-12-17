import json
import operator
import re
import sqlite3
import uuid
from pathlib import Path

from .browser import Browser, WRITES
from .bridge import RateLimited

HELP = {
    "search_posts": "query, subreddit?, sort?, time?, cursor?, ui? (default true, false for JSON pagination)",
    "search_comments": "query, subreddit?, sort?, time? (search page)",
    "get_feed": "subreddit?, sort?, time?, cursor?, ui? (true for page metadata, default false)",
    "get_user_posts": "user, cursor?",
    "get_user_comments": "user, cursor?",
    "get_rules": "subreddit",
    "open_post": "url or post_id",
    "get_comments": "url or post_id, sort? (flat rows with depth/parent_id)",
    "get_comment": "url or post_id, comment_id (one exact comment)",
    "get_replies": "url or post_id, comment_id, sort? (includes root)",
    "search_in_post": "url or post_id, query (loaded comments only)",
    "check_session": "Chrome login indicator",
    "scroll": "scroll current Reddit page and read main text",
    "create_post": "subreddit, title, body, mode? (preview or execute)",
    "comment": "url or post_id, body, mode?",
    "reply": "url or post_id, comment_id, body, mode?",
    "filter": "from, where e.g. {score:{gte:10},subreddit:{eq:'python'}}",
    "sort": "from, by, order? (desc or asc)",
    "select": "from, fields (list)",
    "deduplicate": "from, by? (default id)",
    "merge": "from (list of references or dataset IDs)",
    "limit": "from, limit",
    "load": "from (dataset ID)",
}
OPS = dict(eq=operator.eq, ne=operator.ne, gt=operator.gt, gte=operator.ge,
           lt=operator.lt, lte=operator.le, contains=operator.contains)
LOCAL = {"filter", "sort", "select", "deduplicate", "merge", "limit", "load"}


def render(rows, fmt):
    if fmt == "json":
        return rows
    if fmt == "compact":
        fields = list(dict.fromkeys(k for row in rows for k in row))
        return dict(fields=fields, rows=[[r.get(k) for k in fields] for r in rows])
    if fmt != "markdown":
        raise ValueError("Expected json, compact or markdown")
    return "\n\n---\n\n".join(
        "## " + str(r.get("title") or r.get("type") or "Result") + "\n\n" +
        "  |  ".join(f"{k}={v}" for k, v in r.items() if k not in ("body", "title") and v is not None)
        + "\n\n" + str(r.get("body") or "") for r in rows)


def transform(a, rows):
    op = a["action"]
    if op == "filter":
        rows = [r for r in rows if all(
            r.get(k) is not None and OPS[test](r[k], value)
            for k, tests in a["where"].items() for test, value in tests.items())]
    elif op == "sort":
        key = a["by"]
        rows = sorted([r for r in rows if r.get(key) is not None],
                      key=lambda r: r[key], reverse=a.get("order", "desc") == "desc") + [
                          r for r in rows if r.get(key) is None]
    elif op == "select":
        rows = [{k: r.get(k) for k in a["fields"]} for r in rows]
    elif op == "deduplicate":
        seen = {}
        for r in rows:
            seen.setdefault(r[a.get("by", "id")], r)
        rows = list(seen.values())
    if a.get("limit", "all") != "all":
        rows = rows[:a["limit"]]
    return rows


class Engine:
    def __init__(self, path, browser=None):
        self.browser = browser or Browser()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS datasets(
          id TEXT PRIMARY KEY, created TEXT DEFAULT CURRENT_TIMESTAMP,
          action TEXT, total INTEGER, complete INTEGER);
        CREATE TABLE IF NOT EXISTS records(
          dataset TEXT, pos INTEGER, data TEXT, PRIMARY KEY(dataset,pos));
        """)

    def close(self):
        self.db.close()
        self.browser.close()

    def save(self, op, rows, complete):
        key = "ds_" + uuid.uuid4().hex
        with self.db:
            self.db.execute("INSERT INTO datasets(id,action,total,complete) VALUES(?,?,?,?)",
                            (key, op, len(rows), complete))
            self.db.executemany("INSERT INTO records VALUES(?,?,?)",
                                ((key, i, json.dumps(r, ensure_ascii=False)) for i, r in enumerate(rows)))
        return key

    def dataset(self, dataset_id=None, offset=0, limit=25, format="json"):
        if offset < 0 or not 1 <= limit <= 10000:
            raise ValueError("Invalid page")
        if not dataset_id:
            return {"datasets": [dict(id=i, created=t, action=a, count=n, complete=bool(c))
                    for i,t,a,n,c in self.db.execute(
                        "SELECT * FROM datasets ORDER BY rowid DESC LIMIT ? OFFSET ?", (limit, offset))]}
        meta = self.db.execute("SELECT total,complete FROM datasets WHERE id=?", (dataset_id,)).fetchone()
        if not meta:
            raise ValueError("Unknown dataset")
        rows = [json.loads(r[0]) for r in self.db.execute(
            "SELECT data FROM records WHERE dataset=? AND pos>=? ORDER BY pos LIMIT ?",
            (dataset_id, offset, limit))]
        return dict(total=meta[0], complete=bool(meta[1]), data=render(rows, format),
                    next_offset=offset+len(rows) if offset+len(rows)<meta[0] else None)

    def execute(self, actions, output=None):
        output = output or {}
        fmt = output.get("format", "json")
        render([], fmt)
        size = output.get("preview", 25)
        if type(size) is not int or not 0 <= size <= 10000 or not 1 <= len(actions) <= 100:
            raise ValueError("Use 1..100 actions and preview 0..10000")
        ids = set()
        for i, a in enumerate(actions):
            key = a.get("id", f"s{i+1}")
            if not re.fullmatch("[A-Za-z_][A-Za-z_0-9]*", key) or key in ids:
                raise ValueError("Invalid or duplicate step id")
            ids.add(key)
            if a.get("action") not in HELP:
                raise ValueError("Unknown action, call reddit_help")
            n = a.get("limit", 25)
            if n != "all" and (type(n) is not int or not 1 <= n <= 10000):
                raise ValueError("Invalid limit")
            if a["action"] in WRITES:
                if a.get("mode", "preview") not in ("preview", "execute"):
                    raise ValueError("Invalid mode")
                if a.get("mode") == "execute" and ("foreach" in a or i != len(actions)-1):
                    raise ValueError("Use one explicit write as the final step")
        refs, steps = {}, []
        for i, a in enumerate(actions):
            key, op = a.get("id", f"s{i+1}"), a["action"]
            step = dict(id=key, action=op, status="success", complete=True)
            steps.append(step)
            rows, errors = [], []

            def source(ref):
                if ref.startswith("$"):
                    data, complete = refs[ref[1:].removesuffix(".items")]
                else:
                    result = self.dataset(ref, limit=10000)
                    if result["next_offset"] is not None:
                        raise ValueError("Dataset exceeds 10000 rows")
                    data, complete = result["data"], result["complete"]
                step["complete"] &= complete
                return data

            try:
                if op in LOCAL:
                    src = a.get("from", "$" + steps[-2]["id"] if i else "")
                    if op == "merge":
                        data = [r for ref in src for r in source(ref)]
                    else:
                        data = source(src)
                    rows = transform(a, data)
                else:
                    items = source(a["foreach"]) if "foreach" in a else [None]
                    if len(items) > 100:
                        raise ValueError("Limit foreach to 100 inputs")
                    for index, item in enumerate(items):
                        try:
                            args = {k: (item[v[6:]] if item is not None and isinstance(v, str)
                                        and v.startswith("$item.") else v) for k,v in a.items()}
                            batch, meta = self.browser.read(args)
                            rows.extend(batch)
                            step["complete"] &= meta.get("complete", True)
                            if meta.get("error"):
                                errors.append(dict(index=index, error=meta["error"]))
                            if meta and "foreach" in a:
                                step.setdefault("inputs", []).append(dict(index=index, **meta))
                            elif meta:
                                step.update(meta)
                            if meta.get("error") in ("RATE_LIMITED", "ACCESS_BLOCKED"):
                                step.update(code=meta["error"], retry_after_seconds=meta.get("retry_after_seconds"))
                                break
                        except Exception as exc:
                            errors.append(dict(index=index, error=str(exc)[:500]))
                            if isinstance(exc, RateLimited):
                                step.update(code="RATE_LIMITED", retry_after_seconds=exc.seconds)
                                break
                            if "ACCESS_BLOCKED" in str(exc):
                                step.update(code="ACCESS_BLOCKED")
                                break
                if errors:
                    step.update(errors=errors, status="partial" if rows else "error", complete=False)
                if step["status"] != "error":
                    refs[key] = rows, step["complete"]
                    step.update(count=len(rows), dataset_id=self.save(op, rows, step["complete"]))
                    if key in output.get("include", ids):
                        step.update(data=render(rows[:size], fmt), truncated=len(rows)>size)
            except Exception as exc:
                step.update(status="error", error=str(exc)[:500], complete=False)
            if step.get("code") in ("RATE_LIMITED", "ACCESS_BLOCKED"):
                break
            if step["status"] == "error" and a.get("on_error") != "continue":
                break
        return dict(success=all(s["status"] == "success" for s in steps), steps=steps)
