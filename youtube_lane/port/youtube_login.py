"""Open plain Chrome on the lane's YouTube profile so a PERSON signs in. OURS.

    .venv/Scripts/python.exe port/youtube_login.py [url]

The profile folder is PLAYWRIGHT_PERSISTENT_CONTEXT_DIR from .env, the
team's own setting for where their collectors (Home, subscriptions, chip
rotation, auto-play) find the signed-in browser. It lives outside every repo
and worktree, so it is never committed and never removed with a branch.

Why plain Chrome and not the team's src/youtube_login.py: Google refuses a
sign-in in an automated window ("this browser is not secure", seen
2026-12-09 on our X/Reddit profiles), and their way around that is the
--disable-blink-features=AutomationControlled flag, which hides the
automation; we do not build that (decided 2026-12-09). Here Chrome is started
as a program: no Playwright, no driver, nothing scripted, so a person is the
only one acting in the window. The same pattern as the board's feed-browser
`login` (collect/browser_feeds/session.py).

A run then opens this folder through Playwright with channel="chrome" (the
installed Chrome): on Windows, Chrome binds a profile's saved logins to
Chrome itself, so the bundled Chromium would see it signed out.

The script never sees or stores a password. It waits until the window is
closed. Also the way to look at the account or clear a challenge by hand.
"""

import os
import pathlib
import subprocess
import sys

from dotenv import load_dotenv

load_dotenv()
CHROME = os.getenv("CHROME_PATH", "C:/Program Files/Google/Chrome/Application/chrome.exe")
profile = os.getenv("PLAYWRIGHT_PERSISTENT_CONTEXT_DIR", "").strip()
if not profile:
    sys.exit("PLAYWRIGHT_PERSISTENT_CONTEXT_DIR is not set in .env")
if not pathlib.Path(CHROME).is_file():
    sys.exit(f"Chrome not found at {CHROME!r} (set CHROME_PATH)")
pathlib.Path(profile).mkdir(parents=True, exist_ok=True)
url = sys.argv[1] if len(sys.argv) > 1 else "https://www.youtube.com/"

print(
    f"Opening plain Chrome on {profile}. Sign in to YouTube by hand, check the "
    "account, then close that Chrome window. This waits until you do."
)
# A separate --user-data-dir starts its own Chrome process, apart from any
# Chrome already open, so waiting on it waits for this window.
proc = subprocess.Popen([CHROME, f"--user-data-dir={profile}", "--no-first-run", url])
proc.wait()
print("window closed")
