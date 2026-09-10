"""Shared Playwright session for the read scripts.

Reddit blocks headless Chromium, so every script opens a real window with the
saved session (see `reddit-mcp-setup`). Reads go through Reddit's public `.json`
endpoints; the logged-in session only exists so they are not rate-walled.
"""

from contextlib import contextmanager
from pathlib import Path
import json

from playwright.sync_api import sync_playwright

SESSION_FILE = Path(__file__).resolve().parent.parent / "session.json"


@contextmanager
def reddit_page():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False)
        ctx = browser.new_context(storage_state=str(SESSION_FILE))
        page = ctx.new_page()
        try:
            yield page
        finally:
            browser.close()


def fetch_json(page, url):
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    return json.loads(page.evaluate("() => document.body.innerText"))
