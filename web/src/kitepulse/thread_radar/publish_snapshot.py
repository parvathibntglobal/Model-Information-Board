"""Write the Thread Radar tab's data to a committed file, for the live site.

    py -3.12 web/src/kitepulse/thread_radar/publish_snapshot.py

Writes snapshot/latest.json: the newest Reddit, X and Hacker News run in var/,
shaped exactly as GET /admin/thread-radar/latest returns it (latest.py). Only
what the tab shows, not the run folders (raw payloads, logs, older runs).
Commit and push the file; after the next deploy the live tab reads it, because
var/ never reaches the server.

A platform with no run in var/ is null in the file and says "no run yet" on
live. Nothing is fetched and no model is called.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE))

import latest  # noqa: E402


def main() -> int:
    data = latest.build_latest(REPO_ROOT)
    latest.SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    latest.SNAPSHOT.write_text(text, encoding="utf-8")
    print(f"wrote {latest.SNAPSHOT.relative_to(REPO_ROOT)} ({len(text.encode()) // 1024} KB)")
    for p in latest.PLATFORMS:
        d = data[p]
        if d is None:
            print(f"  {p:7} no run in var/: null, the live tab says 'no run yet'")
            continue
        n = len(d.get("threads") or d.get("posts") or d.get("stories") or [])
        print(f"  {p:7} run {d['run_id']}, {n} {'stories' if p == 'hn' else 'threads'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
