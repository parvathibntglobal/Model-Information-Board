"""Per-platform state on disk, under BROWSER_FEEDS_DIR, outside the repository.

    <dir>/profiles/<platform>/     the browser profile (the logged-in session)
    <dir>/state/<platform>.json    sessions, the pause, stops and resumes
    <dir>/sessions/<date>/<id>.json  one record per session
    <dir>/raw/                     page snapshots, content-hash addressed
    <dir>/browser.lock             held while any browser is open

The directory holds a logged-in session, so it must never sit inside a
repository: `data_dir()` refuses one that does.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

ENV = "BROWSER_FEEDS_DIR"


class StateError(RuntimeError):
    pass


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

    def stop(self, reason: str, session_id: str, at: datetime) -> None:
        entry = {"at": at.isoformat(), "reason": reason, "session_id": session_id}
        self.paused = entry
        self.stops.append(entry)

    def resume(
        self, note: str, at: datetime, *, halt_after: int, halt_window_days: int, after_halt: bool
    ) -> None:
        if self.paused is None:
            raise StateError("not paused; nothing to resume")
        if not note.strip():
            raise StateError("a resume needs a note: what the person saw and did")
        recent = self.stops_since(at - timedelta(days=halt_window_days))
        if len(recent) >= halt_after and not after_halt:
            raise StateError(
                f"HALTED: {len(recent)} stops in the last {halt_window_days} days "
                f"(limit {halt_after}). Resume only after deciding to go on, with --after-halt."
            )
        self.resumes.append({"at": at.isoformat(), "note": note.strip(), "after_halt": after_halt})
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
        sessions=d["sessions"], paused=d["paused"], stops=d["stops"], resumes=d["resumes"]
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
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    os.replace(tmp, p)


def write_session_record(root: Path, record: dict[str, Any]) -> Path:
    day = record["started_at"][:10]
    p = root / "sessions" / day / f"{record['session_id']}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    return p
