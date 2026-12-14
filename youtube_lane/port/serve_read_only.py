"""Serve the lane's API for READING: the team's app, with its job scheduler never started.

`src.internal_api` starts an APScheduler on startup that runs the team's jobs
on their crons: a five-minute pool watchdog (meant to send ntfy alerts), an
hourly monitoring job, weekly discovery jobs through RapidAPI, and more. Plain
`uvicorn src.internal_api:app` therefore runs them, and on 2026-12-11 the
watchdog fired within a minute of a start made only to read articles (its
module is not in the port, so it failed on import and sent nothing).

This removes that startup hook before serving, and refuses to serve if the
hook is not where it was, rather than serving with an unknown scheduler state.
The other startup handler (the database check) is kept. No team file changes.

It also mounts port/lane_admin.py, the admin pages' read-only GETs (no token,
READ ONLY transactions), which is safe only because this binds 127.0.0.1.

Used by Admin -> YouTube lane and the local Videos tab on Blogs
(web/src/ytlane/). Run from anywhere:

    youtube_lane/.venv/Scripts/python.exe youtube_lane/port/serve_read_only.py [port]

with API_AUTH_DISABLED=false in the environment for full sign-in behaviour
(private defect #44: the relevance sort fails with sign-in disabled).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

LANE = Path(__file__).resolve().parents[1]


def main() -> None:
    os.chdir(LANE)  # the app reads .env and config/ relative to the lane folder
    sys.path.insert(0, str(LANE))
    import uvicorn
    from src import internal_api

    app = internal_api.app
    hook = getattr(internal_api, "_start_background_scheduler", None)
    handlers = app.router.on_startup
    if hook is None or hook not in handlers:
        sys.exit(
            "REFUSED: the scheduler's startup hook was not found, so it cannot be "
            "removed; not serving with an unknown scheduler state."
        )
    handlers.remove(hook)
    auth = os.getenv("API_AUTH_DISABLED", "(unset)")
    print(
        f"read-only: scheduler startup hook removed; {len(handlers)} other startup "
        f"handler(s) kept; API_AUTH_DISABLED={auth}",
        flush=True,
    )

    # Admin -> YouTube lane's reads (ours): plain GETs in READ ONLY transactions.
    # Mounted here and nowhere else, because this launcher binds 127.0.0.1 only.
    sys.path.insert(0, str(LANE / "port"))
    import lane_admin

    app.include_router(lane_admin.router)
    print("read-only: lane admin reads mounted at /api/v1/lane-admin", flush=True)

    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8010
    uvicorn.run(app, host="127.0.0.1", port=port)


if __name__ == "__main__":
    main()
