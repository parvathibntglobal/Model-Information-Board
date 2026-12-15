"""
LLM Usage Tracker
==================
Lightweight helper to persist every LLM / external-API call to the
``llm_usage_log`` table.  Import and call from any module after an
HTTP response is received.

Usage (OpenRouter example)::

    from src.llm_usage_tracker import track_llm_usage, extract_usage

    t0 = time.time()
    resp = client.post(...)
    resp_json = resp.json()
    track_llm_usage(
        module="module_9_5",
        step_label="intent_classification",
        model=mdl,
        query_id=query_id,
        http_status=resp.status_code,
        latency_ms=int((time.time() - t0) * 1000),
        **extract_usage(resp_json),
    )

For non-OpenRouter sources (X, Reddit, RapidAPI) pass ``source="x"`` etc.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, Optional

import httpx

logger = logging.getLogger("yt.llm_usage_tracker")


def _fetch_generation_cost(generation_id: str) -> Optional[float]:
    """Fetch cost from OpenRouter's free generation stats endpoint."""
    try:
        from src.settings_provider import get_secret
    except Exception:
        get_secret = lambda k, d=None: os.getenv(k, d)

    api_key = get_secret("OPENROUTER_API_KEY")
    if not api_key or not generation_id:
        logger.debug("_fetch_generation_cost: skipped (api_key=%s, gen_id=%s)",
                      bool(api_key), generation_id)
        return None

    url = f"https://openrouter.ai/api/v1/generation?id={generation_id}"
    headers = {"Authorization": f"Bearer {api_key}"}

    for attempt in range(3):
        try:
            resp = httpx.get(url, headers=headers, timeout=10)
            body = resp.json()
            logger.debug("_fetch_generation_cost attempt %d: status=%d body=%s",
                          attempt, resp.status_code, body)
            if resp.status_code == 200:
                data = body.get("data") or {}
                cost = data.get("total_cost") or data.get("usage")
                if cost is not None:
                    return float(cost)
            if attempt < 2:
                time.sleep(2)
        except Exception as exc:
            logger.debug("_fetch_generation_cost attempt %d error: %s", attempt, exc)
            if attempt < 2:
                time.sleep(2)
    return None


# Per-million-token pricing via OpenRouter: (prompt_cost, completion_cost)
# These reflect OpenRouter's rates (includes their markup).
_MODEL_PRICING: Dict[str, tuple] = {
    "google/gemini-2.5-flash":   (0.30, 2.50),
    "google/gemini-2.0-flash":   (0.10, 0.40),
    "google/gemini-flash-1.5":   (0.075, 0.30),
    "gemini-flash-1.5":          (0.075, 0.30),
    "openai/gpt-4o-mini":        (0.15, 0.60),
    "openai/gpt-4o":             (2.50, 10.00),
    "anthropic/claude-3.5-sonnet": (3.00, 15.00),
}


def _estimate_cost(model: str, prompt_tokens: int, completion_tokens: int) -> Optional[float]:
    """Estimate cost from token counts using known model pricing."""
    pricing = _MODEL_PRICING.get(model)
    if not pricing:
        # Try partial match (e.g. "google/gemini-2.5-flash:free" → "google/gemini-2.5-flash")
        for key, val in _MODEL_PRICING.items():
            if key in model or model in key:
                pricing = val
                break
    if not pricing:
        return None
    prompt_cost, completion_cost = pricing
    return round(
        (prompt_tokens * prompt_cost + completion_tokens * completion_cost) / 1_000_000,
        6,
    )


def extract_usage(resp_json: Dict[str, Any]) -> Dict[str, Any]:
    """Pull token counts and cost from an OpenRouter / OpenAI-compatible response."""
    usage = resp_json.get("usage") or {}
    cost = usage.get("total_cost")
    prompt_tokens = usage.get("prompt_tokens")
    completion_tokens = usage.get("completion_tokens")

    # If OpenRouter didn't include total_cost, estimate from tokens
    if cost is None and (prompt_tokens or completion_tokens):
        model = resp_json.get("model") or ""
        cost = _estimate_cost(model, prompt_tokens or 0, completion_tokens or 0)

    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": usage.get("total_tokens"),
        "cost_usd": cost,
        "generation_id": resp_json.get("id"),
    }


def track_llm_usage(
    module: str,
    step_label: str,
    *,
    source: str = "youtube",
    model: str = "",
    query_id: str = "",
    prompt_tokens: Optional[int] = None,
    completion_tokens: Optional[int] = None,
    total_tokens: Optional[int] = None,
    latency_ms: Optional[int] = None,
    http_status: Optional[int] = None,
    error: Optional[str] = None,
    trace_ref: Optional[str] = None,
    cost_usd: Optional[float] = None,
    generation_id: Optional[str] = None,
) -> None:
    """
    Fire-and-forget INSERT into ``llm_usage_log``.

    Opens a short-lived connection, inserts one row, and swallows any
    exceptions so the caller's pipeline is never disrupted.

    If *cost_usd* is None and *generation_id* is provided, fetches cost
    from OpenRouter's free ``/api/v1/generation`` endpoint.
    """
    if cost_usd is None and generation_id and source == "youtube":
        cost_usd = _fetch_generation_cost(generation_id)

    # Fallback: estimate from tokens if cost still missing
    if cost_usd is None and (prompt_tokens or completion_tokens):
        cost_usd = _estimate_cost(model, prompt_tokens or 0, completion_tokens or 0)

    try:
        from src.db_pool import get_bg_connection
        with get_bg_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO llm_usage_log
                        (source, module, step_label, query_id, model,
                         prompt_tokens, completion_tokens, total_tokens,
                         latency_ms, http_status, error, trace_ref, cost_usd,
                         generation_id)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (generation_id) WHERE generation_id IS NOT NULL
                    DO UPDATE SET
                        module            = EXCLUDED.module,
                        step_label        = EXCLUDED.step_label,
                        query_id          = COALESCE(EXCLUDED.query_id, llm_usage_log.query_id),
                        source            = EXCLUDED.source,
                        trace_ref         = COALESCE(EXCLUDED.trace_ref, llm_usage_log.trace_ref),
                        prompt_tokens     = COALESCE(EXCLUDED.prompt_tokens, llm_usage_log.prompt_tokens),
                        completion_tokens = COALESCE(EXCLUDED.completion_tokens, llm_usage_log.completion_tokens),
                        total_tokens      = COALESCE(EXCLUDED.total_tokens, llm_usage_log.total_tokens),
                        latency_ms        = COALESCE(EXCLUDED.latency_ms, llm_usage_log.latency_ms),
                        http_status       = COALESCE(EXCLUDED.http_status, llm_usage_log.http_status),
                        cost_usd          = COALESCE(EXCLUDED.cost_usd, llm_usage_log.cost_usd),
                        error             = COALESCE(EXCLUDED.error, llm_usage_log.error)
                    """,
                    (
                        source, module, step_label, query_id or None, model,
                        prompt_tokens, completion_tokens, total_tokens,
                        latency_ms, http_status, error, trace_ref, cost_usd,
                        generation_id,
                    ),
                )
            conn.commit()
    except Exception as exc:
        logger.debug("track_llm_usage: failed to persist: %s", exc)
