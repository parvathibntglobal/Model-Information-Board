"""
Multi-Signal Scoring Job — Schedulable cron job for the composite importance scorer.

This job can be:
  1. Registered in the APScheduler via internal_api.py
  2. Triggered manually via API: POST /api/v1/jobs/run-now {"job": "multi_signal_scoring"}
  3. Run standalone: python -m src.jobs.multi_signal_scoring_job

It processes unscored videos in batches and computes 7-signal importance scores.

Configuration (env vars):
  MULTI_SIGNAL_BATCH_LIMIT    Max videos per run (default: 200)
  MULTI_SIGNAL_CHUNK_SIZE     Videos per LLM call (default: 20)
  MULTI_SIGNAL_STATUS_FILTER  Only score this status (default: all NEW/SELECTED/SKIPPED)
  ENABLE_MULTI_SIGNAL_SCORING Enable/disable the cron (default: false)

Suggested cron schedule: "20 */4 * * *" (every 4 hours at :20, offset from other jobs)
Config key: multi_signal_scoring
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, Optional

logger = logging.getLogger("yt.jobs.multi_signal_scoring")


def is_enabled() -> bool:
    """Check if multi-signal scoring is enabled."""
    val = os.getenv("ENABLE_MULTI_SIGNAL_SCORING", "false")
    try:
        from src.settings_provider import get_setting_value
        val = get_setting_value("ENABLE_MULTI_SIGNAL_SCORING") or val
    except Exception:
        pass
    return str(val).strip().lower() in {"1", "true", "yes", "on"}


def run_multi_signal_scoring_job() -> Dict[str, Any]:
    """
    Main job entry point — called by the scheduler or API.

    Returns:
        Dict with job results (total, selected, skipped, elapsed_ms)
    """
    if not is_enabled():
        logger.info("Multi-signal scoring is disabled (ENABLE_MULTI_SIGNAL_SCORING != true)")
        return {"ok": True, "disabled": True, "message": "Multi-signal scoring is disabled"}

    t0 = time.time()
    limit = int(os.getenv("MULTI_SIGNAL_BATCH_LIMIT", "200"))
    status_filter = os.getenv("MULTI_SIGNAL_STATUS_FILTER") or None

    recent_hours = int(os.getenv("MULTI_SIGNAL_RECENT_HOURS", "6"))
    logger.info("Multi-signal scoring job started (limit=%d, status=%s, recent=%dh)", limit, status_filter, recent_hours)

    try:
        from src.agents.multi_signal_selection_agent import run_multi_signal_selection
        result = run_multi_signal_selection(
            limit=limit,
            status_filter=status_filter,
            dry_run=False,
            recent_hours=recent_hours,
        )
    except Exception as exc:
        logger.exception("Multi-signal scoring job failed: %s", exc)
        return {
            "ok": False,
            "error": str(exc),
            "elapsed_ms": int((time.time() - t0) * 1000),
        }

    elapsed_ms = int((time.time() - t0) * 1000)
    result["ok"] = True
    result["elapsed_ms"] = elapsed_ms
    logger.info("Multi-signal scoring job completed in %dms: %s", elapsed_ms, result)
    return result


def run_rescore_all(limit: int = 1000) -> Dict[str, Any]:
    """
    Re-score ALL videos (including already scored ones).
    Useful after prompt/weight changes. Resets importance_score to NULL first.
    """
    logger.info("Re-scoring all videos (limit=%d)", limit)
    conn = None
    try:
        from src.agents.multi_signal_selection_agent import _get_db_connection, _return_db_connection
        conn = _get_db_connection()
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE videos SET importance_score = NULL
                WHERE importance_score IS NOT NULL
                ORDER BY updated_at DESC
                LIMIT %s
            """, (limit,))
            reset_count = cur.rowcount
        conn.commit()
        logger.info("Reset %d videos for re-scoring", reset_count)
    except Exception as exc:
        logger.warning("Failed to reset scores: %s", exc)
        if conn:
            try:
                conn.rollback()
            except Exception:
                pass
    finally:
        if conn:
            try:
                from src.agents.multi_signal_selection_agent import _return_db_connection
                _return_db_connection(conn)
            except Exception:
                pass

    return run_multi_signal_scoring_job()


# ---------------------------------------------------------------------------
# Scheduler integration helpers
# ---------------------------------------------------------------------------

# Config key for APScheduler registration
SCHEDULER_CONFIG_KEY = "multi_signal_scoring"
SCHEDULER_JOB_NAME = "multi_signal_scoring"
DEFAULT_CRON = "20 */4 * * *"  # every 4h at :20


def get_cron_expression() -> str:
    """Get cron expression from settings/env."""
    cron = os.getenv("MULTI_SIGNAL_SCORING_CRON", DEFAULT_CRON)
    try:
        from src.settings_provider import get_setting_value
        cron = get_setting_value("MULTI_SIGNAL_SCORING_CRON") or cron
    except Exception:
        pass
    return cron


# ---------------------------------------------------------------------------
# API endpoint handler (for POST /api/v1/jobs/run-now)
# ---------------------------------------------------------------------------

def handle_run_now_request() -> Dict[str, Any]:
    """
    Handler for manual trigger via API.
    Can be wired into the existing job dispatcher in internal_api.py:

        elif j == "multi_signal_scoring":
            from src.jobs.multi_signal_scoring_job import handle_run_now_request
            return handle_run_now_request()
    """
    return run_multi_signal_scoring_job()


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys
    import json

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )

    try:
        from dotenv import load_dotenv
        load_dotenv()
    except Exception:
        pass

    # Force enable for CLI runs
    os.environ["ENABLE_MULTI_SIGNAL_SCORING"] = "true"

    if "--rescore" in sys.argv:
        limit = int(sys.argv[sys.argv.index("--rescore") + 1]) if len(sys.argv) > sys.argv.index("--rescore") + 1 else 1000
        result = run_rescore_all(limit=limit)
    else:
        result = run_multi_signal_scoring_job()

    print(json.dumps(result, indent=2, default=str))
