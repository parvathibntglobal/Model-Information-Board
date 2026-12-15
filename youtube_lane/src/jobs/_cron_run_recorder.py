"""Small recorder utility for the `cron_runs` observability table.

Each article-related cron (article_generation, srt_backfill, transcription)
inserts one row at start, then updates it at end with final counters/status.
Per-video outcomes live in JSONL files; this layer is summary-only.

Used by:
- src/jobs/article_generation_cron.py
- src/jobs/srt_backfill_cron.py
- src/jobs/transcription_cron.py
"""

from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from typing import Any, Dict, Iterator, Optional

logger = logging.getLogger("yt.cron_run_recorder")


def _insert_start(cron_name: str) -> Optional[int]:
    try:
        from src.db_pool import get_bg_connection
    except Exception:
        logger.debug("cron_run_recorder: db_pool unavailable, skipping start row")
        return None

    try:
        with get_bg_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO cron_runs (cron_name, status, counters) "
                    "VALUES (%s, 'IN_PROGRESS', '{}'::jsonb) RETURNING id",
                    (cron_name,),
                )
                row = cur.fetchone()
                if not row:
                    return None
                # bg_pool returns dict_row by default; fall back to positional access
                # if a downstream consumer reconfigured the cursor.
                if isinstance(row, dict):
                    return int(row["id"])
                return int(row[0])
    except Exception:
        logger.exception("cron_run_recorder: failed to insert start row for %s", cron_name)
        return None


def _update_end(
    run_id: int,
    status: str,
    counters: Dict[str, Any],
    error_summary: Optional[str],
) -> None:
    try:
        from src.db_pool import get_bg_connection
    except Exception:
        return

    try:
        with get_bg_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE cron_runs "
                    "SET ended_at = NOW(), status = %s, counters = %s::jsonb, "
                    "    error_summary = %s "
                    "WHERE id = %s",
                    (status, json.dumps(counters or {}), error_summary, run_id),
                )
    except Exception:
        logger.exception("cron_run_recorder: failed to finalize run_id=%s", run_id)


@contextmanager
def record_cron_run(cron_name: str) -> Iterator[Dict[str, Any]]:
    """Context manager that records one row in `cron_runs`.

    Yields a mutable ``ctx`` dict. The cron updates ``ctx["counters"]`` and
    optionally ``ctx["status"]`` / ``ctx["error_summary"]`` during its run.
    On clean exit the row is finalized as SUCCESS (or whatever the caller
    set in ``ctx["status"]``). On exception the row is finalized as FAILED
    with the exception's repr as ``error_summary``.

    Schema-failure or pool-failure is swallowed -- the cron's main work
    must not break just because observability writes failed.

    Usage::

        with record_cron_run("article_generation") as ctx:
            ctx["counters"]["candidates"] = len(rows)
            ... do work, updating ctx["counters"] ...
            # ctx["status"] defaults to 'SUCCESS' on clean exit
    """
    ctx: Dict[str, Any] = {
        "run_id": _insert_start(cron_name),
        "cron_name": cron_name,
        "counters": {},
        "status": "SUCCESS",
        "error_summary": None,
    }
    try:
        yield ctx
    except BaseException as exc:
        ctx["status"] = "FAILED"
        if not ctx.get("error_summary"):
            ctx["error_summary"] = f"{type(exc).__name__}: {exc}"[:1000]
        raise
    finally:
        rid = ctx.get("run_id")
        if rid is not None:
            _update_end(
                run_id=int(rid),
                status=str(ctx.get("status") or "SUCCESS"),
                counters=ctx.get("counters") or {},
                error_summary=ctx.get("error_summary"),
            )
