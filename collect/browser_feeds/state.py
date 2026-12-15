"""Per-platform state on disk, under BROWSER_FEEDS_DIR, outside the repository.

    <dir>/profiles/<platform>/     the browser profile (the logged-in session)
    <dir>/state/<platform>.json    sessions, the pause, stops and resumes
    <dir>/sessions/<date>/<id>.json           one record per session
    <dir>/sessions/<date>/<id>.posts.html.gz  the kept copy of its posts (parse.py)
    <dir>/sessions/<date>/<id>.page.html.gz   the last full page, ONLY when the
                                              session did not end ok (to read why)
    <dir>/browser.lock             held while any browser is open

Posts' words are kept `retention.clear_text_after_days`; `clear_old_text`
then deletes the two .gz files, the words in the record and selection's
exchange folder for the session, keeping ids, positions and labels.
(Before 2026-12-09 15:00 sessions kept every full page under <dir>/raw/ -
28 MB a session; `reparse` converts such a record.)

The directory holds a logged-in session, so it must never sit inside a
repository: `data_dir()` refuses one that does.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

ENV = "BROWSER_FEEDS_DIR"


class StateError(RuntimeError):
    pass


#: Help text shows a note's place as `<what you checked>`. Inside quotes a shell
#: passes that through as ordinary text, so it is refused here: on 2026-12-10 a
#: Reddit resume after a halt was recorded with the note "<what you checked>",
#: the placeholder run unchanged, as the person's record of what they checked.
_PLACEHOLDER = re.compile(r"<[A-Za-z#][^<>]*>")


def person_note(note: str | None, *, required: bool) -> str | None:
    """A note a person writes into a record of their own judgement (a resume, a
    verdict, what they did, a maker ruling). Returns it stripped, or None when it
    was optional and left out. Refuses an empty note given anyway and any note
    still holding a `<placeholder>`, by name, so text copied from the help can
    never be stored as the person's words."""
    if note is None or not note.strip():
        if required:
            raise StateError("this needs a note: what the person saw and did")
        if note is not None:
            raise StateError("the note is empty: write what you saw and did, or leave --note out")
        return None
    found = _PLACEHOLDER.search(note)
    if found:
        raise StateError(
            f"the note still holds the placeholder {found.group(0)!r}: "
            "replace it with your own words"
        )
    return note.strip()


def data_dir() -> Path:
    # settings() is what loads .env; without it a value set only in .env reads
    # as unset, because nothing else has loaded the file yet.
    from collect.config import settings

    settings()
    raw = os.getenv(ENV, "").strip()
    if not raw:
        raise StateError(
            f"{ENV} is not set. Point it at a folder OUTSIDE any repository "
            "(it will hold logged-in browser profiles), e.g. C:/Users/<you>/.mib-feeds"
        )
    d = Path(raw).expanduser().resolve()
    for parent in (d, *d.parents):
        if (parent / ".git").exists():
            raise StateError(
                f"{ENV}={d} is inside the repository at {parent}; a browser profile must never "
                "be committed"
            )
    return d


@dataclass
class PlatformState:
    sessions: list[dict[str, Any]] = field(default_factory=list)
    paused: dict[str, Any] | None = None
    stops: list[dict[str, Any]] = field(default_factory=list)
    resumes: list[dict[str, Any]] = field(default_factory=list)
    #: The platform objected (guard.objection): off until the team lists this
    #: stop's session in the contract's stops.objections_cleared.
    switched_off: dict[str, Any] | None = None

    # ── reads ────────────────────────────────────────────────────────────

    def sessions_on(self, day) -> list[dict[str, Any]]:
        return [s for s in self.sessions if _at(s["started_at"]).date() == day]

    def last_session_start(self) -> datetime | None:
        return max((_at(s["started_at"]) for s in self.sessions), default=None)

    def stops_since(self, since: datetime) -> list[dict[str, Any]]:
        return [s for s in self.stops if _at(s["at"]) >= since]

    # ── writes (in memory; save() persists) ──────────────────────────────

    def add_session(self, session_id: str, started_at: datetime, outcome: str) -> None:
        self.sessions.append(
            {"id": session_id, "started_at": started_at.isoformat(), "outcome": outcome}
        )

    def stop(self, reason: str, session_id: str, at: datetime, *, objection: bool = False) -> None:
        entry = {"at": at.isoformat(), "reason": reason, "session_id": session_id}
        if objection:
            entry["objection"] = True
            self.switched_off = entry
        self.paused = entry
        self.stops.append(entry)

    def resume(
        self,
        note: str,
        at: datetime,
        *,
        halt_after: int,
        halt_window_days: int,
        after_halt: bool,
        objections_cleared: tuple[str, ...] = (),
    ) -> None:
        off = self.switched_off
        if off is not None and off["session_id"] not in objections_cleared:
            raise StateError(
                f"SWITCHED OFF: the platform objected in {off['session_id']} ({off['reason']}). "
                "resume cannot lift an objection; the team lists that session id under "
                "stops.objections_cleared in contract/browser_feeds.yaml, in a reviewed change"
            )
        if self.paused is None:
            raise StateError("not paused; nothing to resume")
        note = person_note(note, required=True)
        recent = self.stops_since(at - timedelta(days=halt_window_days))
        if len(recent) >= halt_after and not after_halt:
            raise StateError(
                f"HALTED: {len(recent)} stops in the last {halt_window_days} days "
                f"(limit {halt_after}). Resume only after deciding to go on, with --after-halt."
            )
        entry = {"at": at.isoformat(), "note": note.strip(), "after_halt": after_halt}
        if off is not None:
            entry["objection_cleared"] = off["session_id"]
            self.switched_off = None
        self.resumes.append(entry)
        self.paused = None


def _at(s: str) -> datetime:
    return datetime.fromisoformat(s)


def state_path(platform: str, root: Path) -> Path:
    return root / "state" / f"{platform}.json"


def load_state(platform: str, root: Path) -> PlatformState:
    p = state_path(platform, root)
    if not p.exists():
        return PlatformState()
    d = json.loads(p.read_text(encoding="utf-8"))
    return PlatformState(
        sessions=d["sessions"],
        paused=d["paused"],
        stops=d["stops"],
        resumes=d["resumes"],
        # Absent in a state written before 2026-12-11: no objection was recorded
        # then, and none of the stops before it was one (each reason was read).
        switched_off=d.get("switched_off"),
    )


def save_state(platform: str, root: Path, st: PlatformState) -> None:
    p = state_path(platform, root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(
            {
                "sessions": st.sessions,
                "paused": st.paused,
                "stops": st.stops,
                "resumes": st.resumes,
                "switched_off": st.switched_off,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    os.replace(tmp, p)


def session_path(root: Path, record: dict[str, Any], suffix: str = ".json") -> Path:
    """`suffix` is ".json", ".posts.html.gz" or ".page.html.gz"."""
    return root / "sessions" / record["started_at"][:10] / f"{record['session_id']}{suffix}"


def write_session_record(root: Path, record: dict[str, Any]) -> Path:
    p = session_path(root, record)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)
    return p


def write_session_file(root: Path, record: dict[str, Any], suffix: str, data: bytes) -> Path:
    p = session_path(root, record, suffix)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def session_record_paths(root: Path, platform: str | None = None) -> list[Path]:
    """Every session record, `<platform>-<stamp>.json`, oldest first. A file
    beside it with a second suffix (`.sample.json`) is not a record: a session
    id has no dot, so the record's name has exactly one."""
    pattern = f"*/{platform}-*.json" if platform else "*/*.json"
    return sorted(p for p in (root / "sessions").glob(pattern) if p.name.count(".") == 1)


def clear_old_text(root: Path, days: int, now: datetime, *, exchange_dir: str) -> list[str]:
    """Clear the words of every session older than `days`; return their ids.

    Deletes the session's .gz files and sets each post's `text` to None, with
    `text_cleared_at` on the record, so a cleared post reads as "words no
    longer kept", never as a post that had none ('' is that).

    Selection's words go too (2026-12-11): the session's folder under
    `exchange_dir` (each Round 3 request carries the first 400 characters of
    every post, and a reply's reasons may restate them), and each post's
    selection reason and rationale. Status, scores and who decided are kept.
    A cleared session cannot be selected again (`reparse` refuses it), so
    nothing reads the folder afterwards.
    """
    cleared = []
    cutoff = now - timedelta(days=days)
    for p in session_record_paths(root):
        rec = json.loads(p.read_text(encoding="utf-8"))
        if rec.get("text_cleared_at") or datetime.fromisoformat(rec["started_at"]) >= cutoff:
            continue
        # A capture (session.capture) keeps whole pages and the app's data: words too.
        for suffix in (".posts.html.gz", ".page.html.gz", ".capture.json.gz"):
            session_path(root, rec, suffix).unlink(missing_ok=True)
        exchange = Path(exchange_dir) / rec["session_id"]
        if exchange.is_dir():
            shutil.rmtree(exchange)
        for post in rec.get("posts", []):
            post["text"] = None
            if post.get("picture"):  # the picture's words go with the post's
                post["picture"]["text"] = None
            if post.get("selection"):
                post["selection"]["reason"] = None
                post["selection"]["rationale"] = None
        rec["text_cleared_at"] = now.isoformat()
        write_session_record(root, rec)
        cleared.append(rec["session_id"])
    return cleared
