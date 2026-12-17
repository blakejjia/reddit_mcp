import json
import re
from datetime import datetime, timezone
from urllib.parse import urlencode, urljoin, urlsplit

from .bridge import Bridge, RateLimited

ROOT = "https://www.reddit.com"
WRITES = {"comment", "create_post", "reply"}


def comment_ref(item, pid):
    link = urljoin(ROOT, item.get("permalink") or "")
    if item.get("permalink"):
        if thread(link) != pid:
            raise ValueError("Unexpected comment thread")
        cid = name(urlsplit(link).path.rstrip("/").split("/")[-1])
        if cid != pid:
            return cid, link
    cid = name((item.get("id") or "").removeprefix("t1_"))
    return cid, f"{ROOT}/comments/{pid}/_/{cid}/"


def partial(exc):
    meta = dict(complete=False, error=str(exc))
    if isinstance(exc, RateLimited):
        meta.update(code="RATE_LIMITED", retry_after_seconds=exc.seconds)
    return meta


def name(value):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ValueError("Invalid Reddit identifier")
    return value


def thread(url):
    u = urlsplit(url)
    match = re.fullmatch(r"(?:/r/[\w-]+)?/comments/([a-zA-Z0-9]+)(?:/[^/]*){0,3}", u.path)
    if u.scheme != "https" or u.netloc not in ("reddit.com", "www.reddit.com", "old.reddit.com") or not match:
        raise ValueError("Expected a Reddit post permalink")
    return match[1]


def clean(d, kind):
    comment = kind == "t1"
    row = dict(id=d["id"], type="comment" if comment else "post",
               subreddit=d.get("subreddit"), author=d.get("author"),
               url=urljoin(ROOT, d["permalink"]), score=d.get("score"),
               body=(d.get("body" if comment else "selftext") or "").strip("\r\n"),
               content_kind="full")
    if d.get("created_utc"):
        row["created_at"] = datetime.fromtimestamp(d["created_utc"], timezone.utc).isoformat()
    if comment:
        row.update(parent_id=d.get("parent_id"), post_id=d.get("link_id", "").removeprefix("t3_"))
    else:
        row.update(post_id=d["id"], title=d["title"], comment_count=d.get("num_comments"),
                   flair=d.get("link_flair_text"), link=d.get("url"))
    return row


def draft(a):
    op = a["action"]
    if not a["body"].strip():
        raise ValueError("Empty body")
    data = {"body": a["body"], "operation": op}
    if op == "create_post":
        if not a["title"].strip():
            raise ValueError("Empty title")
        data.update(title=a["title"], subreddit=name(a["subreddit"]))
        target = f"/r/{data['subreddit']}/submit/"
    else:
        pid = thread(a["url"]) if "url" in a else name(a["post_id"])
        target = f"/comments/{pid}/"
        data["post_id"] = pid
        if op == "reply":
            data["comment_id"] = name(a["comment_id"])
    return dict(data, url=ROOT + target, status="preview")


class Browser(Bridge):
    def fetch(self, path, **params):
        url = path + ".json?" + urlencode(dict(raw_json=1, **params))
        return self.evaluate("""
            const r=await fetch(""" + json.dumps(url) + """);
            if(!r.ok) return {failure:r.status===429?'RATE_LIMITED':'HTTP '+r.status,
                retry:r.headers.get('Retry-After')};
            if(!r.headers.get('content-type')?.includes('json')) return {failure:'ACCESS_BLOCKED'};
            const data=await r.json();
            const keys=['id','permalink','author','subreddit','body','selftext','title','score',
                'num_comments','link_flair_text','created_utc','link_id','parent_id','depth',
                'url','promoted','replies','children','data','kind','after','rules',
                'description','short_name'];
            if(Array.isArray(data) && r.url.includes("limit=0")) data.splice(1,1,{}); return JSON.parse(JSON.stringify(data,keys));
        """, online=True)

    def search_ui(self, a, limit):
        comments = a["action"] == "search_comments"
        feed = a["action"] == "get_feed"
        scope = "/r/" + name(a["subreddit"]) if a.get("subreddit") else ""
        query = a.get("query", "")
        if scope:
            query = f"subreddit:{a['subreddit']} {query}"
        params = urlencode(dict(q=query, type="comments" if comments else "posts",
                                sort=a.get("sort", "relevance"), t=a.get("time", "all")))
        commands = f"goto {ROOT}/search/?{params}\nwait 900\n"
        selector = "search-sdui-comment-unit" if comments else "search-post-with-content-preview"
        if feed:
            sort = a.get("sort", "hot")
            if sort not in ("hot", "new", "top", "rising"):
                raise ValueError("UI feed sort must be hot, new, top or rising")
            params = urlencode(dict(t=a.get("time", "all")))
            commands = f"goto {ROOT}{scope}/{sort}/?{params}\nwait 1000\n"
            selector = "shreddit-post[permalink]"
        else:
            if not a["query"].strip():
                raise ValueError("Empty query")
            selector = f"[data-testid={selector}]"
        if a.get("cursor"):
            raise ValueError("UI reads do not support cursor. Use ui=false for JSON pagination.")
        found, skipped = {}, 0
        for _ in range(100):
            try:
                cards = self.evaluate("""
                const selector='""" + selector + """';
                for(let i=0;i<12&&!document.querySelector(selector);i++)
                    await new Promise(r=>setTimeout(r,250));
                const cards=document.querySelectorAll(selector);
                if(!cards.length && /no results|couldn.t find any results/i.test(document.body.innerText))
                    return {empty:true};
                return Array.from(cards,e=>{
                    if(e.matches('shreddit-post')){
                        const attr=k=>e.getAttribute(k);
                        return {post:new URL(attr('permalink'),location.origin).href,
                            title:attr('post-title'),author:attr('author'),created_at:attr('created-timestamp'),
                            score:attr('score')===null?null:Number(attr('score')),
                            comment_count:attr('comment-count')===null?null:Number(attr('comment-count')),
                            body:''};
                    }
                    const links=[...e.querySelectorAll('a[href*="/comments/"]')];
                    const post=links[0], comment=links.find(x=>x.pathname.split('/').filter(Boolean).length===6);
                    const counters=[...e.querySelectorAll('faceplate-number')].map(x=>Number(x.getAttribute('number')));
                    const c=e.querySelector('[data-testid=search-comment-content]');
                    const body=c ? c.querySelector('shreddit-stop-propagation')?.innerText :
                        e.querySelector('[data-testid=sdui-post-unit] > search-telemetry-tracker a')?.innerText;
                    const votes=c?.querySelector('faceplate-number')?.getAttribute('number');
                    return {post:post?.origin+post?.pathname, url:comment?.href,
                        author:c?.querySelector('faceplate-hovercard a')?.innerText,
                        created_at:(c||e).querySelector('faceplate-timeago')?.getAttribute('ts'),
                        title:post?.innerText,body:body?.trim()||'',
                        score:c?(votes==null?null:Number(votes)):counters[0],comment_count:counters[1]};
                })
                """, commands)
                if cards == {"empty": True} and not found:
                    return [], dict(source="ui", complete=False)
                if not isinstance(cards, list):
                    raise ValueError("Unexpected Reddit card response")
                before = len(found)
                for card in cards:
                    try:
                        card = dict(card)
                        link = card.pop("post")
                        pid = thread(link)
                        sub = urlsplit(link).path.split("/")[2]
                        if scope and sub.casefold() != a["subreddit"].casefold():
                            continue
                        card.update(subreddit=sub, post_id=pid,
                                    content_kind="snippet" if card["body"] else "metadata")
                        if comments:
                            if thread(card["url"]) != pid:
                                raise ValueError("Mismatched post")
                            key = name(urlsplit(card["url"]).path.rstrip("/").split("/")[-1])
                            card.pop("comment_count", None)
                        else:
                            key = pid
                            card.update(url=link)
                    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
                        skipped += 1
                        continue
                    found[key] = dict(card, id=key, type="comment" if comments else "post")
                    if len(found) >= limit:
                        break
                if len(found) >= limit or len(found) == before:
                    break
                commands = 'eval "()=>window.scrollTo(0,document.documentElement.scrollHeight)"\nwait 1200\n'
            except Exception as exc:
                if not found:
                    raise
                return list(found.values()), partial(exc)
        if not found:
            raise RuntimeError("No recognizable Reddit cards. Check query, login or page layout.")
        return list(found.values()), dict(complete=False, source="ui", skipped=skipped)

    def listing(self, a, limit):
        op = a["action"]
        scope = "/r/" + name(a["subreddit"]) if a.get("subreddit") else ""
        params = {}
        if op == "search_posts":
            path = scope + "/search"
            params.update(q=a["query"], sort=a.get("sort", "relevance"),
                          t=a.get("time", "all"), restrict_sr=int(bool(scope)), type="link")
        elif op == "get_feed":
            path = scope + "/" + name(a.get("sort", "hot"))
            params["t"] = a.get("time", "all")
        else:
            path = "/user/" + name(a["user"]) + ("/comments" if op == "get_user_comments" else "/submitted")
        rows, seen = [], set()
        cursor = a.get("cursor", "")
        for _ in range(100):
            try:
                data = self.fetch(path, limit=min(100, limit-len(rows)), after=cursor, **params)["data"]
                for node in data["children"]:
                    if node["kind"] in ("t1", "t3") and not node["data"].get("promoted"):
                        row = clean(node["data"], node["kind"])
                        if row["id"] not in seen:
                            rows.append(row)
                            seen.add(row["id"])
                nxt = data.get("after")
                if not nxt:
                    return rows, {}
                if cursor == nxt or len(rows) >= limit:
                    return rows[:limit], dict(complete=False, cursor=nxt)
                cursor = nxt
            except Exception as exc:
                if not rows:
                    raise
                return rows, dict(cursor=cursor, **partial(exc))
        return rows, dict(complete=False, cursor=cursor)

    def read(self, a):
        op = a["action"]
        limit = 10000 if a.get("limit") == "all" else a.get("limit", 25)
        if op in WRITES:
            data = draft(a)
            if a.get("mode", "preview") == "preview":
                return [data], {}
            return [self.publish(data)], {}
        if op == "check_session":
            return [self.evaluate("return {valid:!!document.querySelector('#expand-user-drawer-button') && !document.querySelector('#login-button')}", "goto https://www.reddit.com/\nwait 800\n")], {}
        if op == "scroll":
            return [self.evaluate("return {url:location.href,text:document.querySelector('main').innerText.slice(0,4000)}",
                                  'eval "()=>window.scrollBy(0,innerHeight)"\nwait 800\n')], {}
        if op == "search_comments" or (op in ("search_posts", "get_feed") and a.get("ui", op == "search_posts")):
            return self.search_ui(a, limit)
        if op in ("get_feed", "search_posts", "get_user_posts", "get_user_comments"):
            return self.listing(a, limit)
        if op == "get_rules":
            rules = self.fetch("/r/" + name(a["subreddit"]) + "/about/rules")["rules"]
            return [dict(title=r["short_name"], body=r["description"]) for r in rules], {}
        pid = thread(a["url"]) if "url" in a else name(a["post_id"])
        params = dict(sort=a.get("sort", "top"), limit=min(limit, 500))
        if op == "open_post":
            params["limit"] = 0
        if op in ("get_comment", "get_replies"):
            params.update(comment=name(a["comment_id"]), context=0)
            if op == "get_comment":
                params["limit"] = 1
        post, comments = self.fetch("/comments/" + pid + "/", **params)
        if op == "open_post":
            return [clean(post["data"]["children"][0]["data"], "t3")], {}
        stack = list(reversed(comments["data"]["children"]))
        rows, more = [], False
        while stack and len(rows) < limit:
            node = stack.pop()
            if node["kind"] == "more":
                more = True
                continue
            d = node["data"]
            row = clean(d, "t1")
            row.update(post_id=pid, depth=d.get("depth", 0))
            if op == "get_comment":
                if row["id"] == a["comment_id"]:
                    return [row], {}
                continue
            if op != "search_in_post" or a["query"].casefold() in row["body"].casefold():
                rows.append(row)
            if d.get("replies"):
                stack.extend(reversed(d["replies"]["data"]["children"]))
        if op == "get_comment":
            raise ValueError("Comment unavailable in this thread")
        return rows, dict(complete=not (stack or more))

    def publish(self, data):
        op = data["operation"]
        inspect = """
            const alerts=[...document.querySelectorAll('[role=alert],[role=status],faceplate-toast,[slot=error]')]
                .map(e=>e.innerText||e.textContent||'').join(' ');
            if(/doing that too much|take a break|try again in|rate limit|looks like you've been doing/i.test(alerts))
                return {failure:'RATE_LIMITED',retry:alerts};
            const comments=[...document.querySelectorAll('shreddit-comment')].map(e=>({
                id:e.getAttribute('thingid')||e.id, permalink:e.getAttribute('permalink'),
                matches:e.innerText.includes(""" + json.dumps(data["body"]) + """)}));
            return {url:location.href,comments};
        """
        page = self.evaluate(inspect,
                             f"goto {data['url']}\nwait 1200\n")
        if op == "create_post":
            if page["url"].rstrip("/").lower() != data["url"].rstrip("/").lower():
                raise RuntimeError("Wrong community or login required")
            commands = 'fill "textarea[name=title], input[name=title]" ' + json.dumps(data["title"], ensure_ascii=False)
            button = "getByRole('button', { name: 'Post', exact: true })"
            prefix = ""
        else:
            if thread(page["url"]) != data["post_id"]:
                raise RuntimeError("Wrong post")
            prefix = ""
            commands = 'click "faceplate-textarea-input[placeholder*=conversation i]:visible"'
            if op == "reply":
                prefix = f"shreddit-comment[thingid=t1_{data['comment_id']}] "
                commands = f'click "{prefix}button:has-text(Reply)"'
            button = prefix + "button[slot=submit-button]:visible"
        commands += f'\nwait 500\nfill "{prefix}[contenteditable=true]:visible" ' + json.dumps(data["body"], ensure_ascii=False)
        current = self.evaluate(inspect, commands + "\n")
        if current["url"] != page["url"]:
            raise RuntimeError("Unexpected navigation")
        known = set()
        if op != "create_post":
            for item in current["comments"]:
                if item.get("permalink") or item.get("id"):
                    known.add(comment_ref(item, data["post_id"])[0])
        try:
            result = self.evaluate(inspect, f'click "{button}"\nwait 3000\n')
            if op == "create_post":
                if not urlsplit(result["url"]).path.lower().startswith("/r/" + data["subreddit"].lower() + "/comments/"):
                    raise RuntimeError("Unexpected destination")
                return dict(data, id=thread(result["url"]), url=result["url"], status="posted")
            if thread(result["url"]) != data["post_id"]:
                raise RuntimeError("Unexpected destination")
            new = dict(comment_ref(item, data["post_id"]) for item in result["comments"] if item["matches"])
            for cid in known:
                new.pop(cid, None)
            if len(new) == 1:
                cid, link = new.popitem()
                return dict(data, id=cid, permalink=link, status="posted", verified=True)
            raise RuntimeError("Missing new comment")
        except RateLimited:
            raise
        except Exception as exc:
            raise RuntimeError("SUBMISSION_UNKNOWN: inspect Reddit before retrying") from exc
