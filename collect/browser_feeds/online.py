"""Does this machine have internet? Asked before a session opens the browser.

WHY (2026-12-29). A laptop that wakes starts its missed slots at once, before
the Wi-Fi is back. On 2026-12-26 at 11:22 all five feeds failed on their first
page (net::ERR_INTERNET_DISCONNECTED), each failure counted as a stop, and all
five were halted for three days. Of the last five stops recorded for each
platform that day, 20 of 25 were this. A machine with no internet says nothing
about an account, so it is not a stop: the slot is skipped, and nothing is
recorded against the platform.

HOW. A plain TCP connection to each of `network.hosts` (contract/
browser_feeds.yaml), closed at once; nothing is sent and no page is asked for.
ONE host answering means online: a single site being down is that site's own
trouble, and the session's rules judge it. Used by scripts/browser_feeds.py and
the YouTube lane's port/run_job.py.
"""

from __future__ import annotations

import socket
import time
from collections.abc import Callable

PORT = 443
CONNECT_SECONDS = 5.0
POLL_SECONDS = 10.0


def reaches(host: str) -> bool:
    try:
        with socket.create_connection((host, PORT), timeout=CONNECT_SECONDS):
            return True
    except OSError:  # no DNS answer, no route, refused, timed out
        return False


def wait_until_online(
    hosts: tuple[str, ...],
    wait_seconds: int,
    *,
    probe: Callable[[str], bool] = reaches,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> bool:
    """True once any host answers; False when none has after `wait_seconds`.

    Always asks at least once, so a wait of 0 is one question."""
    if not hosts:
        raise ValueError("wait_until_online: no host to ask, so the answer would mean nothing")
    deadline = clock() + wait_seconds
    said = False
    while True:
        if any(probe(h) for h in hosts):
            return True
        left = deadline - clock()
        if left <= 0:
            return False
        if not said:
            print(f"no internet: none of {', '.join(hosts)} answers; "
                  f"waiting up to {wait_seconds} s")
            said = True
        sleep(min(POLL_SECONDS, left))
