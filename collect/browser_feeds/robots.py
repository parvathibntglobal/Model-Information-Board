"""Ask robots.txt about the feed URL, once per session, and say what it answered.

Uses the blog lane's RobotsGate (most-specific-match, `*` and `$`), with the
board's identifying User-Agent. The answer is stored in the session record
whatever `robots.on_disallow` then does with it, so a session that ran against
a Disallow carries that fact beside its data.
"""

from __future__ import annotations

from typing import Any

from collect.adapters.blog.robots import RobotsGate
from collect.http import build_client


def ask(url: str, user_agent: str) -> dict[str, Any]:
    with build_client(user_agent=user_agent) as client:
        decision = RobotsGate(client, user_agent=user_agent).allows(url)
    r = decision.ruling
    return {
        "url": url,
        "allowed": decision.allowed,
        "reason": decision.reason,
        "status": r.status,
        "http_status": r.http_status,
        "crawl_delay": r.crawl_delay,
        "user_agent": user_agent,
    }
