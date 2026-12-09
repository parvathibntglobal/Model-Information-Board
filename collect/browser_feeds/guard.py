"""May this platform run a session now? Pure functions: config, state, clock.

Every reason is returned, not only the first, so a person reading a refusal
sees all of what stands in the way. There is no override: a session that the
guard refuses does not open the browser.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from collect.browser_feeds.config import Config, Platform
from collect.browser_feeds.state import PlatformState


def refusals(cfg: Config, plat: Platform, st: PlatformState, now: datetime) -> list[str]:
    out: list[str] = []
    if not cfg.enabled:
        out.append("the master switch is off (enabled: false)")
    if not plat.enabled:
        out.append(f"{plat.key} is disabled")
    if not plat.account_label:
        out.append(
            f"platforms.{plat.key}.account_label is empty: name the account whose feed this is "
            "(rule 7)"
        )
    if not plat.seed_list:
        out.append(
            f"platforms.{plat.key}.seed_list is empty: say what the account was set up to follow "
            "(rule 7)"
        )
    if st.paused is not None:
        recent = st.stops_since(now - timedelta(days=cfg.halt_window_days))
        halted = len(recent) >= cfg.halt_after_stops
        out.append(
            f"{'HALTED' if halted else 'paused'} since {st.paused['at']}: {st.paused['reason']} "
            f"(session {st.paused['session_id']}). A person checks the account in the browser "
            f"(`login {plat.key}`), then `resume {plat.key} --note ...`"
            + (" --after-halt" if halted else "")
        )
    if plat.quiet_hours.contains(now.hour):
        q = plat.quiet_hours
        out.append(f"quiet hours ({q.start:02d}:00-{q.end:02d}:00 local); it is {now:%H:%M}")
    today = st.sessions_on(now.date())
    if len(today) >= plat.sessions_per_day:
        out.append(f"{len(today)} of {plat.sessions_per_day} sessions already ran today")
    last = st.last_session_start()
    if last is not None:
        ready = last + timedelta(minutes=plat.min_gap_minutes)
        if now < ready:
            out.append(
                f"min gap {plat.min_gap_minutes} min: the last session started {last:%H:%M}, "
                f"next at {ready:%H:%M}"
            )
    return out


def challenge_reason(plat: Platform, url: str, text: str) -> str | None:
    """Name what looks like the platform objecting, or None.

    Matched on the configured fragments only, lowercased. A miss is not proof
    that all is well - the session record keeps every snapshot, so a person
    can see what the page showed.
    """
    u, t = url.lower(), text.lower()
    for frag in plat.challenge_urls:
        if frag in u:
            return f"url contains {frag!r} ({url})"
    for frag in plat.challenge_texts:
        if frag in t:
            return f"page says {frag!r}"
    return None
