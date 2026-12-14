"""The shared browser, from the command line: OURS (2026-12-14).

    .venv/Scripts/python.exe port/browser_control.py status
    .venv/Scripts/python.exe port/browser_control.py resume youtube --note "what you checked"

`status` prints every platform under the shared browser (YouTube and the
browser feeds), read from $BROWSER_FEEDS_DIR, plus who holds the lock. It
writes nothing.

`resume youtube` lifts YouTube's pause after a person has looked at the
profile (port/youtube_profile_check.py) and says what they saw. The feeds'
platforms are resumed with their own tool (scripts/browser_feeds.py resume),
which also applies their halt rule; this one never touches their files.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

LANE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LANE))
sys.path.insert(0, str(LANE / "port"))
os.chdir(LANE)

from dotenv import load_dotenv  # noqa: E402

load_dotenv(LANE / ".env")

from lane_admin import browser_status  # noqa: E402
from src import shared_browser  # noqa: E402


def _status() -> int:
    root = shared_browser.feeds_dir()
    s = browser_status(root, os.getenv("PLAYWRIGHT_PERSISTENT_CONTEXT_DIR"))
    lock = s["lock"]
    if lock is None:
        print("lock: free")
    else:
        alive = {True: "process running", False: "PROCESS GONE (stale)", None: "pid unknown"}
        print(
            f"lock: held by {lock.get('holder')} since {lock.get('at')} "
            f"(pid {lock.get('pid')}, {alive[lock.get('pid_alive')]})"
        )
    for p in s["platforms"]:
        last = p["last_session"] or {}
        line = (
            f"{p['platform']:<9} {p['state'].upper():<12} sessions 7d {p['sessions_7d']:>2}  "
            f"last {last.get('started_at', 'never')[:16]} {last.get('outcome', '')}"
        )
        if p["paused"]:
            line += f"\n          paused: {p['paused'].get('reason')}"
        if not p["profile_exists"]:
            line += "\n          profile folder missing"
        print(line)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    r = sub.add_parser("resume")
    r.add_argument("platform", choices=["youtube"])
    r.add_argument("--note", required=True)
    a = ap.parse_args()
    try:
        if a.cmd == "status":
            return _status()
        shared_browser.resume(shared_browser.feeds_dir(), a.note)
        print("youtube: resumed")
        return 0
    except shared_browser.SharedBrowserRefused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
