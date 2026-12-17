import os
from pathlib import Path

from playwright.sync_api import sync_playwright

SESSION_FILE = Path(os.getenv("REDDIT_SESSION", Path(__file__).resolve().parents[2] / "session.json"))


def setup_session() -> None:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False, executable_path=os.getenv("REDDIT_CHROMIUM"))
        ctx = browser.new_context()
        page = ctx.new_page()
        page.goto("https://www.reddit.com/login", wait_until="domcontentloaded")
        input("Log in to Reddit, then press Enter here to save your session.")
        ctx.storage_state(path=str(SESSION_FILE))
        print(f"Session saved to {SESSION_FILE}")
        browser.close()
