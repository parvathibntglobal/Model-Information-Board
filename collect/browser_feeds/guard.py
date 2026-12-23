"""May this platform run a session now? Pure functions: config, state, clock.

Every reason is returned, not only the first, so a person reading a refusal
sees all of what stands in the way. There is no override: a session that the
guard refuses does not open the browser.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from collect.browser_feeds.config import Config, Platform
from collect.browser_feeds.state import PlatformState


def seed_accounts(plat: Platform) -> list[str] | None:
    """The accounts the seed list names, or None when the file is missing or empty.

    Read at every session and stored in its record: the list grows while the
    account is set up, and the feed it produced is "what X showed an account
    following THESE", as of that session (rule 7).
    """
    p = Path(plat.seed_list)
    if not plat.seed_list or not p.is_file():
        return None
    names = []
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        s = line.split("#", 1)[0].strip()
        if s:
            names.append(s)
    return names or None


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
    elif seed_accounts(plat) is None:
        out.append(
            f"seed list {plat.seed_list} is missing or names no account: one followed account "
            "per line, # for comments"
        )
    off = switched_off(cfg, st)
    if off is not None:
        out.append(
            f"SWITCHED OFF since {off['at']}: the platform objected ({off['reason']}, session "
            f"{off['session_id']}). `resume` cannot lift this. Only the team turns it back on: "
            "list that session id under stops.objections_cleared in "
            "contract/browser_feeds.yaml, in a reviewed change naming who agreed, then `resume`"
        )
    elif st.paused is not None:
        recent = st.stops_since(now - timedelta(days=cfg.halt_window_days))
        halted = len(recent) >= cfg.halt_after_stops
        out.append(
            f"{'HALTED' if halted else 'paused'} since {st.paused['at']}: {st.paused['reason']} "
            f"(session {st.paused['session_id']}). A person checks the account in the browser "
            f"(`login {plat.key}`), then `resume {plat.key} --note ...`"
            + (" --after-halt" if halted else "")
        )
    out.extend(waits(plat, st, now))
    return out


def waits(plat: Platform, st: PlatformState, now: datetime) -> list[str]:
    """The refusals that only mean NOT NOW: quiet hours, the day's sessions
    already run, the minimum gap. Each lifts by itself with time and needs no
    person, so a scheduled slot that meets only these is the guard working as
    designed (#841 review: the exit code stays 0 for them, and a refusal that
    waits on a person - halted, paused, switched off, a setting missing - is 2).
    Part of `refusals`, in the same words and order."""
    out: list[str] = []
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


def challenge(plat: Platform, url: str, text: str) -> tuple[str, str, str] | None:
    """What the page matched: (reason, "url" or "text", the fragment), or None.

    Matched on the configured fragments only, lowercased. A miss is not proof
    that all is well - the session record keeps every snapshot, so a person
    can see what the page showed.
    """
    u, t = url.lower(), text.lower()
    for frag in plat.challenge_urls:
        if frag in u:
            return f"url contains {frag!r} ({url})", "url", frag
    for frag in plat.challenge_texts:
        if frag in t:
            return f"page says {frag!r}", "text", frag
    return None


def challenge_reason(plat: Platform, url: str, text: str) -> str | None:
    """Name what looks like the platform objecting, or None."""
    hit = challenge(plat, url, text)
    return hit[0] if hit else None


#: The feed address answering one of these is the platform refusing us.
OBJECTION_HTTP = (403, 429)


def objection(cfg: Config, hit: tuple[str, str, str] | None, http_status: int | None) -> bool:
    """Is this stop the platform objecting? (#743 review condition 5.)

    A 403 or 429 from the feed, any challenge phrase, and any challenge address
    that `stops.sign_in_url_contains` does not name. Only a listed sign-in page
    is not: a sign-in expires on its own. Fails closed - an address nobody
    classified is an objection - because the cost of the two mistakes is not
    equal: a sign-in read as an objection costs a contract change, an objection
    read as a sign-in costs the account.
    """
    if http_status in OBJECTION_HTTP:
        return True
    if hit is None:
        return False
    _, kind, frag = hit
    if kind == "text":
        return True
    return not any(s in frag for s in cfg.sign_in_url_contains)


def switched_off(cfg: Config, st: PlatformState) -> dict | None:
    """The objection that keeps this platform off, or None once the team listed
    its session in `stops.objections_cleared`."""
    off = st.switched_off
    if off is None or off["session_id"] in cfg.objections_cleared:
        return None
    return off
