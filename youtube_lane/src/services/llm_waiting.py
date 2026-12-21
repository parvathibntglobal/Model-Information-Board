"""Videos a model step could not ask about, kept WAITING. OURS (#795 review, 2026-12-17).

When no model answers a selection call, the team's code falls back: the Home
step and the multi-signal score write a code-only SELECTED or SKIPPED in its
place, and the Subscriptions first round and the keyword search write nothing
but never send the video again. A video the lane's own limits stopped (the
paid model's gate: its cap, its budget, a setting naming another model) or that
nobody answered by hand then reads as decided, or is lost (rules 4 and 6).

This module tells those two cases apart from a model error and keeps the
videos for the next run:

- `note_not_answered(why)` is called by the gate when it refuses a chat call
  and by llm_by_hand when it answers one 503 (no reply, or another model). It
  is per THREAD: a step reads `mark()` before its call and
  `not_answered_since(mark)` in its failure branch, and only then takes the
  waiting path. Any other failure (a model error, a bad answer, a timeout) is
  the team's own and keeps its own fallback.
- `add(step, ids, why)` puts the videos on the step's list; `ids(step)` is
  what the step's next run takes back in, through the same prompt; `done(step,
  ids)` takes off the videos a model decided. A video stays listed, with when
  it was first and last refused and how often, until a model decides it: it is
  never dropped for age (rule 6). `summary_line()` says how many wait, by
  step, at the end of every port/run_job.py run.
- A list that cannot be read is never read as empty: every reader stops with
  WaitingListDamaged, and port/run_job.py moves the file aside before its jobs
  (`set_aside_if_damaged`) and stops that run with an error naming it.

STEPS names the four places the team's code asks for a selection:
    home           agents/home_recommendation_selection_agent (Home job)
    subscriptions  subscription_feed_collector, round 1
    multi_signal   agents/multi_signal_selection_agent (Subscriptions round 3)
    keywords       services/rapidapi_search_client (keyword search job)
The list is var/llm_waiting/waiting.json on the lane's machine, under a lock.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import UTC, datetime
from pathlib import Path

from src.services import file_lock

LOGGER = logging.getLogger("yt.llm_waiting")
WAIT_DIR = Path(__file__).resolve().parents[2] / "var" / "llm_waiting"
STEPS = ("home", "subscriptions", "multi_signal", "keywords")
LOCK_WAIT_SECONDS = 30

_local = threading.local()


def note_not_answered(why: str) -> None:
    """This thread's chat call was not answered because of our own limits."""
    _local.count = getattr(_local, "count", 0) + 1
    _local.why = why


def mark() -> int:
    return getattr(_local, "count", 0)


def not_answered_since(m: int) -> str | None:
    """Why, when a call on this thread since `m` was not answered; else None."""
    return getattr(_local, "why", "not answered") if mark() > m else None


def _id_of(item: dict) -> str:
    return str(item.get("videoId") or item.get("yt_video_id") or "").strip()


def ask_in_chunks(ask, items, size: int, *, on_chunk=None, on_error=None):
    """Ask `ask(chunk)` for each chunk of `items`: (decisions, waiting).

    The team's Subscriptions round 1 and keyword search loops, kept as they
    were (a failed chunk is logged through `on_error(index, exc)` and left),
    with one change: a chunk not answered because of our own limits puts its
    videos in `waiting` ({video id: why}), so the caller lists them.
    """
    decisions: list = []
    waiting: dict[str, str] = {}
    for i in range(0, len(items), size):
        chunk = items[i:i + size]
        asked = mark()
        try:
            got = ask(chunk) or []
        except Exception as exc:  # noqa: BLE001  (the team's loops caught everything)
            if on_error:
                on_error(i // size, exc)
            why = not_answered_since(asked)
            if why:
                for it in chunk:
                    if _id_of(it):
                        waiting[_id_of(it)] = why
            continue
        decisions.extend(got)
        if on_chunk:
            on_chunk(i // size, chunk, got)
    return decisions, waiting


def _file() -> Path:
    return WAIT_DIR / "waiting.json"


def _check(step: str) -> None:
    if step not in STEPS:
        raise ValueError(f"unknown step {step!r}; one of {STEPS}")


class WaitingListDamaged(RuntimeError):
    """The list cannot be read. Never read as an empty one (rule 6, #795 review)."""


def _read() -> dict:
    """The list, or WaitingListDamaged. A damaged list is not an empty one: an
    empty read would let the next `add` write a fresh file, and the videos on
    the old list would be neither waiting nor decided (Subscriptions round 1 and
    the keyword search never send them again). So every reader and writer stops
    here, the file stays where it is, and `set_aside_if_damaged` (run by
    port/run_job.py before any job) is the one place that moves it."""
    path = _file()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("not an object")
        for step, listed in data.items():
            rows_ok = isinstance(listed, dict) and all(isinstance(r, dict) for r in listed.values())
            if not rows_ok:
                raise ValueError(f"step {step!r} is not an object of objects")
        return data
    except ValueError as exc:  # UnicodeDecodeError and JSONDecodeError included
        raise WaitingListDamaged(f"{path} cannot be read: {exc}") from exc


def set_aside_if_damaged() -> Path | None:
    """Move a damaged list aside, keeping it whole; the path it went to, or None.

    port/run_job.py calls this before any job and, when it returns a path, stops
    that run with an error naming it, so the first run to find a damaged list
    fails where a person sees it. The next run starts an empty list; the moved
    file is what a person repairs and moves back to restore the videos on it.
    """
    path = _file()
    if not path.exists():
        return None
    with _locked():
        try:
            _read()
            return None
        except WaitingListDamaged as exc:
            aside = path.with_name(f"waiting.damaged-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json")
            path.replace(aside)
            LOGGER.error("llm_waiting.damaged moved=%s error=%s", aside, exc)
            return aside


def _write(data: dict) -> None:
    path = _file()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def _locked():
    return file_lock.locked(WAIT_DIR / "waiting.lock", LOCK_WAIT_SECONDS)


def add(step: str, ids, why: str) -> int:
    """List `ids` as waiting for `step`. Returns how many wait for it now."""
    _check(step)
    ids = [str(i).strip() for i in ids if str(i or "").strip()]
    if not ids:
        return len(_read().get(step, {}))
    now = datetime.now(UTC).isoformat()
    with _locked():
        data = _read()
        listed = data.setdefault(step, {})
        for vid in ids:
            row = listed.setdefault(vid, {"since": now, "times": 0})
            row["last"], row["why"] = now, why
            row["times"] = int(row.get("times", 0)) + 1
        _write(data)
        LOGGER.warning("llm_waiting.add step=%s added=%d waiting=%d why=%s",
                       step, len(ids), len(listed), why)
        return len(listed)


def ids(step: str) -> list[str]:
    """The videos waiting for `step`, oldest first."""
    _check(step)
    listed = _read().get(step, {})
    return sorted(listed, key=lambda v: (str(listed[v].get("since", "")), v))


def done(step: str, ids) -> int:
    """Take off `ids` (a model decided them). Returns how many still wait."""
    _check(step)
    gone = {str(i).strip() for i in ids if str(i or "").strip()}
    with _locked():
        data = _read()
        listed = data.get(step, {})
        hit = gone & set(listed)
        if hit:
            for vid in hit:
                del listed[vid]
            _write(data)
        return len(listed)


#: The stored fields a step's payload is rebuilt from, for videos still NEW.
STILL_NEW_SQL = """
    SELECT yt_video_id, title, COALESCE(description, '') AS description,
           duration_sec, view_count, watch_url
      FROM videos
     WHERE yt_video_id = ANY(%s) AND status::text = 'NEW'
"""


def still_new(conn, step: str, exclude=()) -> list[dict]:
    """The videos waiting for `step` that are still NEW, as stored, oldest first.

    One no longer NEW was decided some other way since, so it leaves the list.
    """
    skip = {str(i) for i in exclude}
    waiting = [w for w in ids(step) if w not in skip]
    if not waiting:
        return []
    with conn.cursor() as cur:
        cur.execute(STILL_NEW_SQL, (waiting,))
        cols = [d[0] for d in cur.description]
        found = {r[0]: dict(zip(cols, r, strict=True)) for r in cur.fetchall()}
    gone = [w for w in waiting if w not in found]
    if gone:
        done(step, gone)
    return [found[w] for w in waiting if w in found]


def counts() -> dict[str, int]:
    data = _read()
    return {step: len(data.get(step, {})) for step in STEPS}


def summary_line() -> str:
    """One line for the end of every run (port/run_job.py, next to the spend
    line): how many videos wait for a model, by step. Without it a refusal that
    goes on for days reads as a quiet lane (rules 4 and 9, #795 review)."""
    try:
        got = counts()
    except WaitingListDamaged as exc:
        return f"WAITING FOR A MODEL: list damaged ({exc}); the next run moves it aside and stops"
    total = sum(got.values())
    by_step = ", ".join(f"{step} {got[step]}" for step in STEPS)
    return f"waiting for a model: {total} videos ({by_step})"
