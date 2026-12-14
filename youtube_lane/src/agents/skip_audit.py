"""An equal-chance sample of SKIPPED videos, processed like SELECTED ones (ours).

LANE RULE (anooj 2026-12-14, #748 review point 2). Selection is a gate: a
SKIPPED video never gets captions or an article, so a wrong skip is invisible.
The board's CLAUDE.md rule 8 says an unmeasured check may not gate, and this is
the measurement: every SKIPPED video gets exactly ONE draw, and a drawn video
goes on to captions and an article. A person reading that article and marking
the video's verdict sees whether the skip was right.

How the draw works:
- The batch is every video whose status or selection_status is SKIPPED and
  that has no row in skip_audit_draw yet, whatever skipped it (the team's
  model, the Home agent, or our lane rules; skip_reason is kept per row so the
  three can be told apart later).
- ceil(rate x batch) of them are drawn, uniformly at random, with a seed
  stored on every row so the same batch re-draws the same videos.
- Every video in the batch gets a row, drawn or not, so the denominator is in
  the table (rule 7): drawn over all rows of one draw_id is the rate applied.

A drawn video still passes the caption job's other filters (length, live,
age), exactly as a SELECTED one does.

The rate is in config/selection_audit.yaml. There is no default here: a
missing file or key raises, so the caption job never runs without its sample.
"""

from __future__ import annotations

import math
import random
import secrets
import uuid
from pathlib import Path
from typing import Any

import yaml

CONFIG = Path(__file__).resolve().parents[2] / "config" / "selection_audit.yaml"


def load_rate(path: Path = CONFIG) -> float:
    """The sample rate from config. Raises when it is missing or out of range."""
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    if "skipped_sample_rate" not in cfg:
        raise KeyError(f"skipped_sample_rate is not set in {path}")
    rate = float(cfg["skipped_sample_rate"])
    if not 0 < rate <= 1:
        raise ValueError(f"skipped_sample_rate must be in (0, 1], got {rate}")
    return rate


def choose(ids: list[str], rate: float, seed: int) -> set[str]:
    """ceil(rate x len(ids)) of `ids`, each with an equal chance."""
    if not ids:
        return set()
    k = min(len(ids), math.ceil(rate * len(ids)))
    return set(random.Random(seed).sample(sorted(ids), k))


_UNDRAWN = """
    SELECT v.yt_video_id, v.status::text AS status, v.skip_reason
    FROM videos v
    WHERE (v.status::text = 'SKIPPED' OR v.selection_status::text = 'SKIPPED')
      AND v.status::text <> 'REJECTED'
      AND (v.selection_status IS NULL OR v.selection_status::text <> 'REJECTED')
      AND NOT EXISTS (SELECT 1 FROM skip_audit_draw d WHERE d.yt_video_id = v.yt_video_id)
"""


def draw(conn, rate: float | None = None, seed: int | None = None) -> dict[str, Any]:
    """Give every undrawn SKIPPED video its one draw. Commits. Returns the counts."""
    rate = load_rate() if rate is None else rate
    seed = secrets.randbits(63) if seed is None else seed
    with conn.cursor() as cur:
        cur.execute(_UNDRAWN)
        rows = cur.fetchall()
    cols = ("yt_video_id", "status", "skip_reason")
    rows = [r if isinstance(r, dict) else dict(zip(cols, r, strict=True)) for r in rows]
    if not rows:
        return {"batch": 0, "drawn": 0, "rate": rate, "draw_id": None}
    chosen = choose([r["yt_video_id"] for r in rows], rate, seed)
    draw_id = uuid.uuid4().hex[:12]
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO skip_audit_draw (yt_video_id, draw_id, drawn, rate, batch_size, seed, "
            "status_at_draw, skip_reason) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (yt_video_id) DO NOTHING",
            [
                (r["yt_video_id"], draw_id, r["yt_video_id"] in chosen, rate, len(rows), seed,
                 r["status"], r["skip_reason"])
                for r in rows
            ],
        )
    conn.commit()
    return {"batch": len(rows), "drawn": len(chosen), "rate": rate, "draw_id": draw_id}


#: The caption job's status condition, with the sample let through. A drawn
#: video passes even though it is SKIPPED; REJECTED never does.
CANDIDATE_STATUS_SQL = """(
      (     v.status::text NOT IN ('SKIPPED','REJECTED','NEW')
        AND (v.selection_status IS NULL OR v.selection_status::text NOT IN ('SKIPPED','REJECTED')) )
   OR (     v.status::text <> 'REJECTED'
        AND EXISTS (SELECT 1 FROM skip_audit_draw d
                     WHERE d.yt_video_id = v.yt_video_id AND d.drawn) )
)"""
