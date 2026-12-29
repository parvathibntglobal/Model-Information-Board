"""OURS (LANE RULE, 2026-12-14): YouTube shares ONE browser with the board's
browser feeds (X, Reddit, GitHub, daily.dev, Substack).

anooj, 2026-12-14: the YouTube lane and the browser feeds become one project.
The first step is that they cannot run Chrome at the same time, and that
YouTube stops the way a feed platform stops:

1. ONE LOCK. Every YouTube browser collector already opens Chrome only inside
   `src.browser_lock.browser_profile_lock`; that now also takes
   `$BROWSER_FEEDS_DIR/browser.lock`, the feeds' own lock, taken by the
   feeds' own code since 2026-12-16 (collect/browser_feeds/lock.py): created
   with O_EXCL, JSON {holder, pid, pid_started, at}. A run waits up to
   `lock_wait_seconds` for a live holder and then refuses naming it; a lock
   whose process has ended is released, saying whose it was. Until 2026-12-16
   it was refused AT ONCE and a dead holder's lock waited for a person.

2. ONE KIND OF STOP. `$BROWSER_FEEDS_DIR/state/youtube.json` has the feeds'
   state keys (sessions, paused, stops, resumes, switched_off). Anything other
   than a clean run PAUSES YouTube until a person resumes it with a note
   (`port/browser_control.py resume youtube --note "..."`), as the feeds do: a
   sign-in wall (AuthenticationRequiredError) or any error inside the browser
   block. A paused or switched-off YouTube refuses before Chrome opens.

3. AN OBJECTION SWITCHES YOUTUBE OFF (anooj 2026-12-14, "fix the youtube
   block page"; the feeds' condition 5). Every YouTube browser collector calls
   `check_page` after it opens a page. A block, "unusual traffic" or bot-check
   page, or a 403/429 on the page itself (config/browser_stops.yaml), is
   recorded as `switched_off` AT ONCE, the browser context is CLOSED and
   `YouTubeObjected` is raised. Recording and closing come before the raise
   because the team's collectors catch broad `Exception`s and retried a block
   page up to 3 times after a 60 s wait: with the state written and the browser
   gone, no handler can carry on. `resume` cannot lift it; only the team can,
   by listing the session id under `objections_cleared` in that file, in a
   reviewed change. A sign-in address there only pauses, as before.

4. A DAILY CAP AND ROBOTS.TXT (anooj 2026-12-14, "add robots.txt and daily
   cap for youtube"). At most `sessions_per_day` sessions start on one local
   date, whatever their outcome. Before Chrome opens, robots.txt is asked
   about the job's own pages (`robots.pages`), through the board's RobotsGate
   with the board's identifying USER_AGENT; every youtube.com page check_page
   then sees is asked on the same gate. The answers stay on the session record.
   Under `on_disallow: stop` a Disallow refuses the run before Chrome opens,
   or pauses YouTube when a later page is disallowed. A cap or robots refusal
   is not a session: nothing is recorded and nothing pauses.

No fallback (rule 12): an unset BROWSER_FEEDS_DIR refuses, by name, rather
than running with a private lock nobody else checks.
"""

from __future__ import annotations

import contextlib
import json
import os
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

ENV = "BROWSER_FEEDS_DIR"
PLATFORM = "youtube"
LOCK_NAME = "browser.lock"
#: What counts as a sign-in and what as YouTube objecting (no defaults in code).
STOPS_PATH = Path(__file__).resolve().parents[1] / "config" / "browser_stops.yaml"
_STOP_LISTS = (
    "sign_in_url_contains",
    "challenge_url_contains",
    "challenge_texts",
    "challenge_selectors",
    "objections_cleared",
)
#: A page answering one of these is YouTube refusing us (the feeds' OBJECTION_HTTP).
OBJECTION_HTTP = (403, 429)

#: The session `youtube_session` is running, so an objection names it.
_current_session: str | None = None
#: That session's robots.txt gate and the answers it gave (check_page adds to them).
_session_gate: Any = None
_session_robots: list[dict[str, Any]] = []
#: Hosts whose pages check_page asks robots.txt about: YouTube's own. A sign-in
#: or consent page elsewhere is judged by the sign-in and challenge rules.
ROBOTS_HOSTS = ("www.youtube.com", "youtube.com", "m.youtube.com")
#: The repository root, for the board's RobotsGate and HTTP client.
REPO_ROOT = Path(__file__).resolve().parents[2]


class SharedBrowserRefused(RuntimeError):
    """The shared browser cannot be used now: say why, start nothing."""


class YouTubeObjected(RuntimeError):
    """YouTube showed a block page: it is switched off and the browser is closed."""


def stops_config(path: Path | None = None) -> dict[str, Any]:
    """config/browser_stops.yaml, checked. A missing file, a missing list or a
    non-string entry refuses (rule 12): an empty list must be written, never assumed."""
    import yaml

    p = path or STOPS_PATH
    if not p.exists():
        raise SharedBrowserRefused(f"{p} is missing: YouTube will not run without its stop rules")
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    out: dict[str, Any] = {}
    for key in _STOP_LISTS:
        val = data.get(key)
        if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
            raise SharedBrowserRefused(f"{p}: `{key}` must be a list of non-empty strings")
        keep_case = key in ("challenge_selectors", "objections_cleared")
        out[key] = tuple(x.strip() if keep_case else _norm(x) for x in val)
    cap = data.get("sessions_per_day")
    if not _whole(cap) or cap < 1:
        raise SharedBrowserRefused(f"{p}: `sessions_per_day` must be a whole number of 1 or more")
    out["sessions_per_day"] = cap
    gap = data.get("min_gap_minutes")
    if not _whole(gap) or gap < 0:
        raise SharedBrowserRefused(f"{p}: `min_gap_minutes` must be a whole number of 0 or more")
    out["min_gap_minutes"] = gap
    wait = data.get("lock_wait_seconds")
    if not _whole(wait) or wait < 0:
        raise SharedBrowserRefused(f"{p}: `lock_wait_seconds` must be a whole number of 0 or more")
    out["lock_wait_seconds"] = wait
    quiet = data.get("quiet_hours")
    q = (quiet.get("start"), quiet.get("end")) if isinstance(quiet, dict) else (None, None)
    if not all(_whole(h) and 0 <= h <= 23 for h in q) or q[0] == q[1]:
        raise SharedBrowserRefused(
            f"{p}: `quiet_hours` must be {{start, end}}, two different hours 0-23"
        )
    out["quiet_hours"] = q
    robots = data.get("robots")
    if not isinstance(robots, dict) or robots.get("on_disallow") not in ("stop", "record"):
        raise SharedBrowserRefused(f"{p}: `robots.on_disallow` must be stop or record")
    pages = robots.get("pages")
    if not isinstance(pages, dict) or not all(
        isinstance(v, list)
        and v
        and all(isinstance(u, str) and u.startswith("https://") for u in v)
        for v in pages.values()
    ):
        raise SharedBrowserRefused(f"{p}: `robots.pages` maps each job to https:// addresses")
    out["robots_on_disallow"] = robots["on_disallow"]
    out["robots_pages"] = {str(k): tuple(v) for k, v in pages.items()}
    return out


# ── robots.txt (the board's own gate and identifying User-Agent) ───────────


@contextlib.contextmanager
def _open_gate() -> Iterator[Any]:
    """The board's RobotsGate on a client with the board's USER_AGENT (the lane's
    .env). No USER_AGENT, or one without a contact URL, refuses (collect/http.py)."""
    import sys

    if str(REPO_ROOT) not in sys.path:
        sys.path.append(str(REPO_ROOT))
    from collect.adapters.blog.robots import RobotsGate
    from collect.http import UserAgentError, build_client

    ua = os.getenv("USER_AGENT", "")
    try:
        client = build_client(user_agent=ua)
    except UserAgentError as exc:
        raise SharedBrowserRefused(f"robots.txt cannot be asked: {exc}") from None
    with client:
        yield RobotsGate(client, user_agent=ua)


def _robots_answer(gate: Any, url: str) -> dict[str, Any]:
    d = gate.allows(url)
    return {
        "url": url,
        "allowed": bool(d.allowed),
        "reason": d.reason,
        "http_status": getattr(d.ruling, "http_status", None),
        "at": _now().isoformat(),
    }


def sessions_today(st: dict[str, Any], now: datetime | None = None) -> int:
    """Sessions that STARTED on the machine's local date, whatever their outcome."""
    today = (now or _now()).date()
    n = 0
    for s in st.get("sessions") or []:
        try:
            started = datetime.fromisoformat(s["started_at"])
        except (KeyError, TypeError, ValueError):
            continue
        if started.astimezone().date() == today:
            n += 1
    return n


def _whole(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def in_quiet_hours(quiet: tuple[int, int], hour: int) -> bool:
    """The feeds' rule (collect/browser_feeds/config.py QuietHours): start
    inclusive, end exclusive, machine-local, and the window may wrap midnight."""
    start, end = quiet
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end


def last_session_start(st: dict[str, Any]) -> datetime | None:
    """When the latest recorded session started, whatever its outcome."""
    starts = []
    for s in st.get("sessions") or []:
        try:
            starts.append(datetime.fromisoformat(s["started_at"]).astimezone())
        except (KeyError, TypeError, ValueError):
            continue
    return max(starts, default=None)


def refusals(cfg: dict[str, Any], st: dict[str, Any], now: datetime | None = None) -> list[str]:
    """Every reason YouTube may not start a session now, not only the first (the
    feeds' guard.refusals). Read before Chrome opens and before the lock; a
    refusal is not a session, so nothing is recorded and nothing pauses.

    The gap and the quiet hours are the feeds' own two rules, added for YouTube
    on 2026-12-16 when it moved from runs by hand to Windows tasks (anooj:
    "adopt everything we can" from the team's scheduler, which kept a 60-minute
    gap and quiet hours for its chip runs)."""
    now = now or _now()
    out: list[str] = []
    if st.get("switched_off"):
        off = st["switched_off"]
        out.append(
            f"YouTube is SWITCHED OFF since {off.get('at')} ({off.get('reason')}). Only the "
            f"team turns it back on: session {off.get('session_id')} under "
            f"objections_cleared in {STOPS_PATH}, then a resume with a note"
        )
    elif st.get("paused"):
        p = st["paused"]
        out.append(
            f"YouTube is PAUSED since {p.get('at')} ({p.get('reason')}). A person checks "
            'the profile, then: port/browser_control.py resume youtube --note "what you checked"'
        )
    out.extend(waits(cfg, st, now))
    return out


def waits(cfg: dict[str, Any], st: dict[str, Any], now: datetime) -> list[str]:
    """The refusals that only mean NOT NOW: quiet hours, the day's sessions
    already run, the minimum gap. Each lifts by itself with time and needs no
    person (the feeds' guard.waits, #841; port/run_job.py exits 0 for these,
    #858 review). Part of `refusals`, in the same words and order."""
    out: list[str] = []
    if in_quiet_hours(cfg["quiet_hours"], now.hour):
        start, end = cfg["quiet_hours"]
        out.append(f"quiet hours ({start:02d}:00-{end:02d}:00 local); it is {now:%H:%M}")
    ran = sessions_today(st, now)
    if ran >= cfg["sessions_per_day"]:
        out.append(
            f"{ran} of {cfg['sessions_per_day']} YouTube sessions already ran today "
            f"(sessions_per_day in {STOPS_PATH})"
        )
    last = last_session_start(st)
    if last is not None:
        ready = last + timedelta(minutes=cfg["min_gap_minutes"])
        if now < ready:
            out.append(
                f"min gap {cfg['min_gap_minutes']} min: the last YouTube session started "
                f"{last:%H:%M}, next at {ready:%H:%M}"
            )
    return out


def _norm(s: str) -> str:
    return (s or "").replace("’", "'").replace("‘", "'").lower()


def feeds_dir() -> Path:
    raw = os.getenv(ENV, "").strip()
    if not raw:
        raise SharedBrowserRefused(
            f"{ENV} is not set (.env): YouTube shares the browser lock and the stop "
            "state with the browser feeds and will not run with a private lock"
        )
    return Path(raw)


def _now() -> datetime:
    return datetime.now().astimezone()


# ── state (the feeds' keys, so one reader reads all six platforms) ─────────


def state_path(root: Path) -> Path:
    return root / "state" / f"{PLATFORM}.json"


def load_state(root: Path) -> dict[str, Any]:
    p = state_path(root)
    if not p.exists():
        return {"sessions": [], "paused": None, "stops": [], "resumes": [], "switched_off": None}
    d = json.loads(p.read_text(encoding="utf-8"))
    d.setdefault("switched_off", None)
    return d


def save_state(root: Path, st: dict[str, Any]) -> None:
    p = state_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(
            {k: st.get(k) for k in ("sessions", "paused", "stops", "resumes", "switched_off")},
            indent=2,
        ),
        encoding="utf-8",
    )
    os.replace(tmp, p)


def resume(root: Path, note: str) -> dict[str, Any]:
    """A person lifts YouTube's pause, saying what they checked. Never an objection."""
    note = (note or "").strip()
    if not note:
        raise SharedBrowserRefused("a resume needs a note: what the person saw and did")
    if "<" in note and ">" in note:
        raise SharedBrowserRefused("the note still holds a <placeholder>: write what you checked")
    st = load_state(root)
    off = st.get("switched_off")
    entry: dict[str, Any] = {"at": _now().isoformat(), "note": note, "after_halt": False}
    if off:
        if off.get("session_id") not in stops_config()["objections_cleared"]:
            raise SharedBrowserRefused(
                f"SWITCHED OFF: YouTube objected in session {off.get('session_id')} "
                f"({off.get('reason')}). resume cannot lift an objection; the team lists that "
                f"session id under objections_cleared in {STOPS_PATH}, in a reviewed change"
            )
        entry["objection_cleared"] = off.get("session_id")
        st["switched_off"] = None
    if st.get("paused") is None and not entry.get("objection_cleared"):
        raise SharedBrowserRefused("not paused; nothing to resume")
    st["resumes"].append(entry)
    st["paused"] = None
    save_state(root, st)
    return st


# ── the page check: sign-in pauses, an objection switches YouTube off ──────


def check_page(page: Any, where: str, response: Any = None) -> None:
    """Run after every page a YouTube collector opens. Returns quietly when the
    page matched nothing (which is not proof all is well).

    Order: a 403/429 on the page, a challenge address, a challenge phrase in the
    VISIBLE text, a challenge element, are all an objection; a sign-in address
    raises AuthenticationRequiredError, which pauses (youtube_session)."""
    from src.exceptions import AuthenticationRequiredError

    cfg = stops_config()
    url = str(getattr(page, "url", "") or "")
    u = _norm(url)
    status = getattr(response, "status", None) if response is not None else None
    if status in OBJECTION_HTTP:
        _object(page, where, f"HTTP {status} at {url}")
    for frag in cfg["challenge_url_contains"]:
        if frag in u:
            _object(page, where, f"address contains {frag!r} ({url})")
    try:
        text = _norm(page.inner_text("body", timeout=5_000))
    except Exception:
        text = ""  # unreadable text is a miss, never an objection by itself
    for phrase in cfg["challenge_texts"]:
        if phrase in text:
            _object(page, where, f"page says {phrase!r} ({url})")
    for sel in cfg["challenge_selectors"]:
        try:
            found = page.query_selector(sel)
        except Exception:
            found = None
        if found:
            _object(page, where, f"page has {sel!r} ({url})")
    for frag in cfg["sign_in_url_contains"]:
        if frag in u:
            raise AuthenticationRequiredError(f"sign-in page in {where}: {url}")
    _check_robots(url, where, cfg)


def _check_robots(url: str, where: str, cfg: dict[str, Any]) -> None:
    """robots.txt for a youtube.com page the collector opened (2026-12-14). Asked
    through the session's gate (one fetch per origin); the answer joins the session
    record. A Disallow under `stop` raises, which pauses YouTube (youtube_session)."""
    from urllib.parse import urlsplit

    if _session_gate is None or (urlsplit(url).hostname or "") not in ROBOTS_HOSTS:
        return
    if any(a["url"] == url for a in _session_robots):
        return
    ans = _robots_answer(_session_gate, url)
    ans["where"] = where
    _session_robots.append(ans)
    if not ans["allowed"] and cfg["robots_on_disallow"] == "stop":
        raise SharedBrowserRefused(f"robots.txt disallows {url} ({ans['reason']}) in {where}")


def _object(page: Any, where: str, reason: str) -> None:
    """Switch YouTube off NOW, close the browser, then raise."""
    root = feeds_dir()
    st = load_state(root)
    sid = _current_session or f"{PLATFORM}-outside-session-{_now().strftime('%Y%m%dT%H%M%S')}"
    entry = {
        "at": _now().isoformat(),
        "reason": f"objection in {where}: {reason}"[:300],
        "session_id": sid,
        "objection": True,
    }
    st["switched_off"] = entry
    st["paused"] = entry
    st["stops"].append(entry)
    save_state(root, st)
    with contextlib.suppress(Exception):
        page.context.close()
    raise YouTubeObjected(f"YouTube is SWITCHED OFF: {entry['reason']}")


# ── the lock (the feeds' format) ─────────────────────────────────────────


def lock_holder(root: Path) -> dict[str, Any] | None:
    p = root / LOCK_NAME
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"holder": "unreadable lock file", "pid": None, "at": None}


def _lock(root: Path, holder: str, wait_seconds: int):
    """The board's own lock, collect/browser_feeds/lock.py, so the lane and the
    feeds take it by one piece of code (2026-12-16): a bounded wait for a live
    holder, a dead holder's lock released, and a refusal naming the holder."""
    import logging
    import sys

    if str(REPO_ROOT) not in sys.path:
        sys.path.append(str(REPO_ROOT))
    from collect.browser_feeds.lock import browser_lock

    log = logging.getLogger("yt.shared_browser")
    return browser_lock(
        root,
        holder,
        wait_seconds,
        make_error=lambda msg: SharedBrowserRefused(f"shared {msg}"),
        say=log.warning,
    )


# ── one YouTube browser session ──────────────────────────────────────────


@contextlib.contextmanager
def youtube_session(job: str) -> Iterator[str]:
    """Refuse if YouTube is off, paused, over today's cap, or disallowed by
    robots.txt for the job's pages; then take the shared lock, record the run,
    and pause YouTube on anything but a clean exit. Yields the session id."""
    global _session_gate, _session_robots
    root = feeds_dir()
    cfg = stops_config()  # refuse before Chrome opens if the stop rules cannot be read
    pages = cfg["robots_pages"].get(job)
    if not pages:
        raise SharedBrowserRefused(
            f"job {job!r} names no pages under robots.pages in {STOPS_PATH}: robots.txt "
            "is asked about a job's pages before Chrome opens, so name them there first"
        )
    st = load_state(root)
    refused_now = refusals(cfg, st)
    if refused_now:
        raise SharedBrowserRefused("; ".join(refused_now))

    started = _now()
    session_id = f"{PLATFORM}-{started.strftime('%Y%m%dT%H%M%S')}"
    with contextlib.ExitStack() as stack:
        # ROBOTS.TXT BEFORE CHROME OPENS: the job's own pages, then (check_page)
        # every youtube.com page it goes on to open, on the same gate.
        gate = stack.enter_context(_open_gate())
        answers = [dict(_robots_answer(gate, u), where="before start") for u in pages]
        refused = [a for a in answers if not a["allowed"]]
        if refused and cfg["robots_on_disallow"] == "stop":
            raise SharedBrowserRefused(
                "robots.txt disallows " + "; ".join(f"{a['url']} ({a['reason']})" for a in refused)
            )
        _session_gate, _session_robots = gate, answers
        try:
            with _session(root, job, session_id, started, cfg["lock_wait_seconds"]) as sid:
                yield sid
        finally:
            _session_gate, _session_robots = None, []


@contextlib.contextmanager
def _session(
    root: Path, job: str, session_id: str, started: datetime, wait_seconds: int
) -> Iterator[str]:
    """The lock, the session record and the pause, once the refusals have passed."""
    from src.exceptions import AuthenticationRequiredError

    global _current_session
    outcome, reason = "ok", None
    with _lock(root, f"run {session_id} ({job})", wait_seconds):
        # Asked again once the lock is held: while this run waited, the other
        # YouTube job may have run, and its session counts against the cap and
        # the gap. Refused here, before the record, it is still not a session.
        again = refusals(stops_config(), load_state(root))
        if again:
            raise SharedBrowserRefused("after waiting for the lock: " + "; ".join(again))
        _current_session = session_id
        try:
            yield session_id
        except AuthenticationRequiredError as exc:
            outcome, reason = "login_wall", f"signed out ({job}): {exc}"[:300]
            raise
        except BaseException as exc:
            outcome, reason = "error", f"{type(exc).__name__} in {job}: {exc}"[:300]
            raise
        finally:
            _current_session = None
            st = load_state(root)  # re-read: a person, or check_page, may have written
            off = st.get("switched_off") or {}
            objected = off.get("session_id") == session_id
            if objected:
                # Recorded when it was seen, even if a collector swallowed the raise.
                outcome = "objection"
            st["sessions"].append(
                {
                    "id": session_id,
                    "started_at": started.isoformat(),
                    "outcome": outcome,
                    "job": job,
                    "robots": list(_session_robots),
                }
            )
            if outcome != "ok" and not objected:
                entry = {"at": _now().isoformat(), "reason": reason, "session_id": session_id}
                st["paused"] = entry
                st["stops"].append(entry)
            save_state(root, st)
