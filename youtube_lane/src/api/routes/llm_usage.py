"""
LLM Usage Analytics API
========================
Endpoints for monitoring OpenRouter / external API call usage:
  GET /api/v1/llm-usage/summary   — aggregated stats by module / source
  GET /api/v1/llm-usage/daily     — daily time-series
  GET /api/v1/llm-usage/recent    — recent individual calls (debugging)
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from psycopg.rows import dict_row

from src.api.utils import get_db_connection, require_auth, API_PREFIX

router = APIRouter(prefix=f"{API_PREFIX}", tags=["llm_usage"])


def _since_from_range(range_token: Optional[str], default: str = "7d") -> datetime:
    token = (range_token or default).strip().lower()
    mapping = {"24h": 1, "7d": 7, "30d": 30, "90d": 90}
    days = mapping.get(token, 7)
    return datetime.now(timezone.utc) - timedelta(days=days)


@router.get("/llm-usage/summary")
def llm_usage_summary(
    range: Optional[str] = Query(None, description="24h|7d|30d|90d"),
    source: Optional[str] = Query(None, description="openrouter|x|rapidapi|..."),
    module: Optional[str] = Query(None, description="module_9_5|newsletter|..."),
    auth: None = Depends(require_auth),
):
    """
    Aggregated usage stats grouped by source + module + step_label.
    """
    since = _since_from_range(range)
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT source,
                       module,
                       step_label,
                       COUNT(*)                          AS call_count,
                       SUM(prompt_tokens)                AS total_prompt_tokens,
                       SUM(completion_tokens)            AS total_completion_tokens,
                       SUM(total_tokens)                 AS total_tokens,
                       SUM(cost_usd)                     AS total_cost_usd,
                       ROUND(AVG(latency_ms))::int       AS avg_latency_ms,
                       COUNT(*) FILTER (WHERE error IS NOT NULL) AS error_count,
                       MIN(created_at)                   AS first_call,
                       MAX(created_at)                   AS last_call
                FROM llm_usage_log
                WHERE created_at >= %s
                  AND (%s::text IS NULL OR source = %s)
                  AND (%s::text IS NULL OR module = %s)
                GROUP BY source, module, step_label
                ORDER BY call_count DESC
                """,
                (since, source, source, module, module),
            )
            rows = cur.fetchall() or []

        # Compute totals
        total_calls = sum(r["call_count"] for r in rows)
        total_prompt = sum(r["total_prompt_tokens"] or 0 for r in rows)
        total_completion = sum(r["total_completion_tokens"] or 0 for r in rows)
        total_errors = sum(r["error_count"] for r in rows)
        total_cost = sum(float(r["total_cost_usd"] or 0) for r in rows)

        return {
            "range": range or "7d",
            "since": since.isoformat(),
            "totals": {
                "calls": total_calls,
                "prompt_tokens": total_prompt,
                "completion_tokens": total_completion,
                "total_tokens": total_prompt + total_completion,
                "total_cost_usd": round(total_cost, 6) if total_cost else None,
                "errors": total_errors,
            },
            "items": [
                {
                    "source": r["source"],
                    "module": r["module"],
                    "step_label": r["step_label"],
                    "call_count": r["call_count"],
                    "total_prompt_tokens": r["total_prompt_tokens"] or 0,
                    "total_completion_tokens": r["total_completion_tokens"] or 0,
                    "total_tokens": r["total_tokens"] or 0,
                    "total_cost_usd": float(r["total_cost_usd"]) if r["total_cost_usd"] else None,
                    "avg_latency_ms": r["avg_latency_ms"] or 0,
                    "error_count": r["error_count"],
                    "first_call": r["first_call"].isoformat() if r["first_call"] else None,
                    "last_call": r["last_call"].isoformat() if r["last_call"] else None,
                }
                for r in rows
            ],
        }
    finally:
        conn.close()


@router.get("/llm-usage/daily")
def llm_usage_daily(
    range: Optional[str] = Query(None, description="7d|30d|90d"),
    source: Optional[str] = Query(None),
    module: Optional[str] = Query(None),
    auth: None = Depends(require_auth),
):
    """
    Daily time-series of LLM call counts and token usage.
    """
    since = _since_from_range(range, "30d")
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT date_trunc('day', created_at)::date AS day,
                       COUNT(*)                          AS calls,
                       SUM(prompt_tokens)                AS prompt_tokens,
                       SUM(completion_tokens)            AS completion_tokens,
                       SUM(total_tokens)                 AS total_tokens,
                       SUM(cost_usd)                     AS total_cost_usd,
                       ROUND(AVG(latency_ms))::int       AS avg_latency_ms,
                       COUNT(*) FILTER (WHERE error IS NOT NULL) AS errors
                FROM llm_usage_log
                WHERE created_at >= %s
                  AND (%s::text IS NULL OR source = %s)
                  AND (%s::text IS NULL OR module = %s)
                GROUP BY 1
                ORDER BY 1
                """,
                (since, source, source, module, module),
            )
            rows = cur.fetchall() or []

        return {
            "range": range or "30d",
            "series": [
                {
                    "date": r["day"].isoformat(),
                    "calls": r["calls"],
                    "prompt_tokens": r["prompt_tokens"] or 0,
                    "completion_tokens": r["completion_tokens"] or 0,
                    "total_tokens": r["total_tokens"] or 0,
                    "total_cost_usd": float(r["total_cost_usd"]) if r["total_cost_usd"] else None,
                    "avg_latency_ms": r["avg_latency_ms"] or 0,
                    "errors": r["errors"],
                }
                for r in rows
            ],
        }
    finally:
        conn.close()


@router.get("/llm-usage/recent")
def llm_usage_recent(
    limit: int = Query(50, ge=1, le=2000),
    source: Optional[str] = Query(None),
    module: Optional[str] = Query(None),
    query_id: Optional[str] = Query(None),
    from_date: Optional[str] = Query(None, description="Start date YYYY-MM-DD"),
    to_date: Optional[str] = Query(None, description="End date YYYY-MM-DD (inclusive)"),
    auth: None = Depends(require_auth),
):
    """
    Recent individual LLM calls for debugging / inspection.
    Supports date range filtering via from_date / to_date.
    """
    # Parse date strings to datetime
    since_dt = None
    until_dt = None
    if from_date:
        since_dt = datetime.strptime(from_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    if to_date:
        until_dt = datetime.strptime(to_date, "%Y-%m-%d").replace(tzinfo=timezone.utc) + timedelta(days=1)

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT id, created_at, source, module, step_label, query_id,
                       model, prompt_tokens, completion_tokens, total_tokens,
                       latency_ms, cost_usd, http_status, error
                FROM llm_usage_log
                WHERE (%s::text IS NULL OR source = %s)
                  AND (%s::text IS NULL OR module = %s)
                  AND (%s::text IS NULL OR query_id = %s)
                  AND (%s::timestamptz IS NULL OR created_at >= %s)
                  AND (%s::timestamptz IS NULL OR created_at < %s)
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (source, source, module, module, query_id, query_id,
                 since_dt, since_dt, until_dt, until_dt, limit),
            )
            rows = cur.fetchall() or []

        return {
            "items": [
                {
                    "id": r["id"],
                    "created_at": r["created_at"].isoformat() if r["created_at"] else None,
                    "source": r["source"],
                    "module": r["module"],
                    "step_label": r["step_label"],
                    "query_id": r["query_id"],
                    "model": r["model"],
                    "prompt_tokens": r["prompt_tokens"],
                    "completion_tokens": r["completion_tokens"],
                    "total_tokens": r["total_tokens"],
                    "latency_ms": r["latency_ms"],
                    "cost_usd": float(r["cost_usd"]) if r["cost_usd"] else None,
                    "http_status": r["http_status"],
                    "error": r["error"],
                }
                for r in rows
            ],
        }
    finally:
        conn.close()
