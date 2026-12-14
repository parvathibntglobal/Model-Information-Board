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

   NOT DONE: an objection (block or "unusual traffic" page) switching YouTube
   off. The team's collectors do not detect one; that needs the page, which
   this module never sees. Until it is built a block page shows up as an error
   and pauses YouTube, which a person reads before resuming.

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


class SharedBrowserRefused(RuntimeError):
    """The shared browser cannot be used now: say why, start nothing."""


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
    if st.get("switched_off"):
        raise SharedBrowserRefused(
            "SWITCHED OFF: YouTube objected; resume cannot lift an objection"
        )
    if st.get("paused") is None:
        raise SharedBrowserRefused("not paused; nothing to resume")
    st["resumes"].append({"at": _now().isoformat(), "note": note, "after_halt": False})
    st["paused"] = None
    save_state(root, st)
    return st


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

    root = feeds_dir()
    st = load_state(root)
    if st.get("switched_off"):
        off = st["switched_off"]
        raise SharedBrowserRefused(
            f"YouTube is SWITCHED OFF since {off.get('at')} ({off.get('reason')})"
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
        try:
            yield session_id
        except AuthenticationRequiredError as exc:
            outcome, reason = "login_wall", f"signed out ({job}): {exc}"[:300]
            raise
        except BaseException as exc:
            outcome, reason = "error", f"{type(exc).__name__} in {job}: {exc}"[:300]
            raise
        finally:
            st = load_state(root)  # re-read: a person may have written meanwhile
            st["sessions"].append(
                {"id": session_id, "started_at": started.isoformat(), "outcome": outcome, "job": job}
            )
            if outcome != "ok":
                entry = {"at": _now().isoformat(), "reason": reason, "session_id": session_id}
                st["paused"] = entry
                st["stops"].append(entry)
            save_state(root, st)
