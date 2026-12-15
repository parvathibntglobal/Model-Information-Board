"""The log of board trust decisions, shared by channel_trust.py (writes it) and
apply_trust_list.py (reads it). OURS (PROPOSED 2026-12-16, anooj,
feat/channel-trust-suggestions; #765 review, point 2).

The path comes from this file's own location, never the working folder: a run
started from anywhere else would otherwise write one log and read another, and
the list would undo a board decision without a word.

Times are compared whole. A board decision wins over the trusted-channel list
when it was made at or after the list's `approved_on`. `approved_on` may be a
date or a time with a timezone; a date alone is read as the start of that day in
UTC, so a board decision made on the same day as the list's approval wins (the
list cannot say which came first). A time without a timezone is refused: it
could be read either way.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time
from pathlib import Path

LANE = Path(__file__).resolve().parents[1]
LOG = LANE / "var" / "channel_trust" / "decisions.jsonl"


def approved_at(value) -> datetime:
    """The list's `approved_on` (as YAML loads it) as an aware datetime."""
    if isinstance(value, datetime):
        got = value
    elif isinstance(value, date):
        return datetime.combine(value, time(0), tzinfo=UTC)
    else:
        text = str(value or "").strip()
        if not text:
            raise ValueError("approved_on is empty")
        if len(text) == 10:
            return datetime.combine(date.fromisoformat(text), time(0), tzinfo=UTC)
        got = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if got.tzinfo is None:
        raise ValueError(f"approved_on {value!r} has a time without a timezone; "
                         "write it with one (e.g. +05:30 or Z), or give the date alone")
    return got


def board_last(path: Path = LOG) -> dict[str, datetime]:
    """{channel_id: the latest board decision's time} from the log; {} when there
    is no log yet (no board decision has been applied on this machine)."""
    out: dict[str, datetime] = {}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        e = json.loads(line)
        at = datetime.fromisoformat(e["at"])
        if at.tzinfo is None:
            raise ValueError(f"{path.name}: {e['at']!r} has no timezone")
        cid = e["channel_id"]
        if cid not in out or at > out[cid]:
            out[cid] = at
    return out


def board_wins(board_at: datetime | None, list_approved: datetime) -> bool:
    """Does the board decision stand against the list approved at `list_approved`?"""
    return board_at is not None and board_at >= list_approved
