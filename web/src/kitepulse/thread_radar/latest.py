"""What Admin -> Kite Pulse -> Thread Radar shows: the latest threads per platform.

One builder for two readers, so the snapshot is exactly what the tab shows:

  judge/app.py  GET /admin/thread-radar/latest -> load_latest()
  publish_snapshot.py                          -> build_latest(), written to SNAPSHOT

Where each platform comes from:

  Reddit       run.py       -> var/thread-radar/<run>/review.json
               the NEWEST run holding any Reddit thread (`--only x` writes none)
  X            try_reach.py -> var/thread-radar-reach/<run>/result.json
               every post the reach search found, best fit first as written
  Hacker News  try_hn.py    -> var/thread-radar-hn/<run>/result.json
               stories, each with its candidate comments, passed through

`var/` is gitignored and left out of the Docker image, so the live server has
no run. There, a platform with no run in `var/` is read from SNAPSHOT, a file
committed by publish_snapshot.py. A platform in neither is null and the tab says
"no run yet" (rule 4). No database, no model call, nothing written here.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

PLATFORMS = ("reddit", "x", "hn")
SNAPSHOT = Path(__file__).resolve().parent / "snapshot" / "latest.json"
_RUN_ID = re.compile(r"^\d{8}T\d{6}Z$")


class RunUnreadable(Exception):
    """A run file (or the snapshot) exists and is not valid JSON."""


def _runs(folder: Path, name: str):
    """(run id, parsed file) for each run folder holding `name`, newest first."""
    if not folder.is_dir():
        return
    for d in sorted(folder.iterdir(), reverse=True):
        path = d / name
        if not (d.is_dir() and _RUN_ID.match(d.name) and path.is_file()):
            continue
        try:
            yield d.name, json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise RunUnreadable(
                f"{name} in {folder.name}/{d.name} could not be read: {e}") from None


def _reach_check(check: dict | None) -> dict | None:
    """One of the model's two X checks (the post; the post with its replies):
    its state, the failures code found, and what the model answered."""
    if not check:
        return None
    return {"state": check.get("state"), "check_failures": check.get("check_failures") or [],
            **(check.get("arguments") or {})}


def _reach_post(p: dict) -> dict:
    """One post from try_reach.py's result.json, as the X tab shows it. A
    null count stays null (rule 6); `fit` null means the model never rated it."""
    m = p.get("model") or {}
    eng = p.get("engagement") or {}
    return {
        "url": p.get("url"), "author": p.get("place"), "created": p.get("created"),
        "text": p.get("text"), "status": p.get("status"), "drop_reason": p.get("drop_reason"),
        "found_by": p.get("found_by_all") or [], "fit": p.get("fit"),
        "fit_from": m.get("fit_from"), "note": m.get("note"),
        "likes": eng.get("likes"), "replies": eng.get("replies", p.get("comments")),
        "views": eng.get("views"),
        "post_check": _reach_check(m.get("post_check")),
        "conversation_check": _reach_check(m.get("conversation_check")),
        "replies_read": p.get("replies") or [],
    }


def _reach_summary(result: dict) -> dict:
    return {k: result.get(k) for k in (
        "phrases", "min_faves", "min_replies", "x_calls", "model", "posts_unique",
        "after_prefilter", "judged")}


def build_latest(repo_root: Path) -> dict:
    """The newest run of each platform under `repo_root/var`, shaped for the tab."""
    var = repo_root / "var"
    out: dict[str, dict | None] = dict.fromkeys(PLATFORMS)
    for run_id, review in _runs(var / "thread-radar", "review.json"):
        threads = [t for t in review.get("threads") or [] if t.get("platform") == "reddit"]
        if threads:
            out["reddit"] = {
                "run_id": run_id, "run_at": review.get("run_at"),
                "model": review.get("model"),
                "source": (review.get("sources") or {}).get("reddit"),
                "how_ordered": review.get("how_ordered"), "threads": threads}
            break
    for run_id, result in _runs(var / "thread-radar-reach", "result.json"):
        out["x"] = {"run_id": run_id, **_reach_summary(result),
                    "posts": [_reach_post(p) for p in result.get("posts") or []]}
        break
    for run_id, result in _runs(var / "thread-radar-hn", "result.json"):
        out["hn"] = {"run_id": run_id, **{k: result.get(k) for k in (
            "run_at", "days", "counts", "how_ordered", "stories", "research", "model")}}
        break
    return out


def load_latest(repo_root: Path, snapshot: Path = SNAPSHOT) -> dict:
    """build_latest(), with each platform that has no run in var/ read from the
    committed snapshot instead. Locally a newer run wins; on live, where var/ is
    empty, every platform comes from the snapshot."""
    out = build_latest(repo_root)
    if all(out[p] is not None for p in PLATFORMS) or not snapshot.is_file():
        return out
    try:
        snap = json.loads(snapshot.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RunUnreadable(f"{snapshot.name} could not be read: {e}") from None
    for p in PLATFORMS:
        if out[p] is None:
            out[p] = snap.get(p)
    return out
