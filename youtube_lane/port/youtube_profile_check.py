"""Is the lane's YouTube profile signed in, as the collectors will open it? OURS.

    .venv/Scripts/python.exe port/youtube_profile_check.py

Opens PLAYWRIGHT_PERSISTENT_CONTEXT_DIR through Playwright with
channel="chrome" (the installed Chrome; the bundled Chromium cannot read
Chrome's saved login on Windows), loads youtube.com once, and reads the
masthead: the account button (#avatar-btn) means signed in, a sign-in link
means signed out. No scrolling, no clicks, no automation-hiding flag. Prints
only the verdict, never the account's name or address.
"""

import contextlib
import os
import sys

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

load_dotenv()
profile = os.getenv("PLAYWRIGHT_PERSISTENT_CONTEXT_DIR", "").strip()
if not profile or not os.path.isdir(profile):
    sys.exit(f"profile folder missing: {profile!r} (run port/youtube_login.py first)")

with sync_playwright() as p:
    ctx = p.chromium.launch_persistent_context(
        user_data_dir=profile, channel="chrome", headless=False
    )
    try:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto("https://www.youtube.com/", wait_until="domcontentloaded", timeout=45000)
        with contextlib.suppress(Exception):
            page.wait_for_selector("#avatar-btn, a[href*='ServiceLogin']", timeout=20000)
        signed_in = page.locator("#avatar-btn").count() > 0
        sign_in_link = page.locator("a[href*='ServiceLogin']").count() > 0
    finally:
        ctx.close()

if signed_in:
    print("SIGNED IN: the account button is on the page")
elif sign_in_link:
    print("SIGNED OUT: YouTube shows a sign-in link")
else:
    print("UNKNOWN: neither the account button nor a sign-in link appeared within 20 s")
sys.exit(0 if signed_in else 1)
