"""OURS (LANE RULE, 2026-12-14): YouTube shares ONE browser with the board's
browser feeds (X, Reddit, GitHub, daily.dev, Substack).

anooj, 2026-12-14: the YouTube lane and the browser feeds become one project.
The first step is that they cannot run Chrome at the same time, and that
YouTube stops the way a feed platform stops:

1. ONE LOCK. Every YouTube browser collector already opens Chrome only inside
   `src.browser_lock.browser_profile_lock`; that now also takes
   `$BROWSER_FEEDS_DIR/browser.lock`, the feeds' own lock, in the feeds'
   format (collect/browser_feeds/session.py `browser_lock`): created with
   O_EXCL, JSON {holder, pid, at}, refused AT ONCE naming the holder. A feed
   run refuses while YouTube holds it, and YouTube refuses while a feed does.
   The feeds' session (#746) agreed on 2026-12-14 to say before changing that
   file's path or format.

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

No fallback (rule 12): an unset BROWSER_FEEDS_DIR refuses, by name, rather
than running with a private lock nobody else checks.
"""

from __future__ import annotations

import contextlib
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

ENV = "BROWSER_FEEDS_DIR"
PLATFORM = "youtube"
LOCK_NAME = "browser.lock"
#: What counts as a sign-in and what as YouTube objecting (no defaults in code).
STOPS_PATH = Path(__file__).resolve().parents[1] / "config" / "browser_stops.yaml"
_STOP_LISTS = ("sign_in_url_contains", "challenge_url_contains", "challenge_texts",
               "challenge_selectors", "objections_cleared")
#: A page answering one of these is YouTube refusing us (the feeds' OBJECTION_HTTP).
OBJECTION_HTTP = (403, 429)

#: The session `youtube_session` is running, so an objection names it.
_current_session: str | None = None


class SharedBrowserRefused(RuntimeError):
    """The shared browser cannot be used now: say why, start nothing."""


class YouTubeObjected(RuntimeError):
    """YouTube showed a block page: it is switched off and the browser is closed."""


def stops_config(path: Path | None = None) -> dict[str, tuple[str, ...]]:
    """config/browser_stops.yaml, checked. A missing file, a missing list or a
    non-string entry refuses (rule 12): an empty list must be written, never assumed."""
    import yaml

    p = path or STOPS_PATH
    if not p.exists():
        raise SharedBrowserRefused(f"{p} is missing: YouTube will not run without its stop rules")
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    out: dict[str, tuple[str, ...]] = {}
    for key in _STOP_LISTS:
        val = data.get(key)
        if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
            raise SharedBrowserRefused(f"{p}: `{key}` must be a list of non-empty strings")
        keep_case = key in ("challenge_selectors", "objections_cleared")
        out[key] = tuple(x.strip() if keep_case else _norm(x) for x in val)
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


def _object(page: Any, where: str, reason: str) -> None:
    """Switch YouTube off NOW, close the browser, then raise."""
    root = feeds_dir()
    st = load_state(root)
    sid = _current_session or f"{PLATFORM}-outside-session-{_now().strftime('%Y%m%dT%H%M%S')}"
    entry = {"at": _now().isoformat(), "reason": f"objection in {where}: {reason}"[:300],
             "session_id": sid, "objection": True}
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


@contextlib.contextmanager
def _lock(root: Path, holder: str) -> Iterator[None]:
    path = root / LOCK_NAME
    root.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        held = path.read_text(encoding="utf-8", errors="replace") if path.exists() else "?"
        raise SharedBrowserRefused(
            f"the shared browser lock is held: {held}. If no browser from the lane or the "
            f"feeds is open, the last run died holding it; delete {path} by hand."
        ) from None
    try:
        os.write(
            fd,
            json.dumps({"holder": holder, "pid": os.getpid(), "at": _now().isoformat()}).encode(),
        )
        os.close(fd)
        yield
    finally:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()


# ── one YouTube browser session ──────────────────────────────────────────


@contextlib.contextmanager
def youtube_session(job: str) -> Iterator[str]:
    """Refuse if YouTube is paused or off, take the shared lock, record the run,
    and pause YouTube on anything but a clean exit. Yields the session id."""
    from src.exceptions import AuthenticationRequiredError

    global _current_session
    root = feeds_dir()
    stops_config()  # refuse before Chrome opens if the stop rules cannot be read
    st = load_state(root)
    if st.get("switched_off"):
        off = st["switched_off"]
        raise SharedBrowserRefused(
            f"YouTube is SWITCHED OFF since {off.get('at')} ({off.get('reason')}). Only the "
            f"team turns it back on: session {off.get('session_id')} under "
            f"objections_cleared in {STOPS_PATH}, then a resume with a note"
        )
    if st.get("paused"):
        p = st["paused"]
        raise SharedBrowserRefused(
            f"YouTube is PAUSED since {p.get('at')} ({p.get('reason')}). A person checks "
            'the profile, then: port/browser_control.py resume youtube --note "what you checked"'
        )

    started = _now()
    session_id = f"{PLATFORM}-{started.strftime('%Y%m%dT%H%M%S')}"
    outcome, reason = "ok", None
    with _lock(root, f"run {session_id} ({job})"):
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
                {"id": session_id, "started_at": started.isoformat(), "outcome": outcome, "job": job}
            )
            if outcome != "ok" and not objected:
                entry = {"at": _now().isoformat(), "reason": reason, "session_id": session_id}
                st["paused"] = entry
                st["stops"].append(entry)
            save_state(root, st)
