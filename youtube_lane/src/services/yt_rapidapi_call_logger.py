"""YouTube RapidAPI call logger: one rapidapi_call_log row per YT-API call.
OURS, not the team's.

Why it exists: the team's YouTube clients (rapidapi_search_client,
rapidapi_channel_client, the discovery jobs) record RapidAPI calls only in
log files (logs/rapid_search, logs/channel_details_rapidapi). Their X
pipeline records every call in the rapidapi_call_log table
(src/x/twitter/rapidapi_logger.py, migration 169), and the YouTube calls
spend on RapidAPI in the same way. So without this module, YouTube spend
would not appear in the database once the lane switches from the
official-API bridge to RapidAPI.

What it copies from the team's X logger, unchanged in meaning:
- the row: the same columns, the same rate-limit headers read into them;
- units_consumed = the drop in x-ratelimit-rapid-free-plans-hard-limit-remaining
  since the previous call to the same host (process-local), NULL when that
  cannot be derived (first call, a refill, or the header absent);
- a failed write never breaks the API call.

What differs, and why:
- The X logger wraps requests.get, because the X clients call it directly.
  The YouTube clients call httpx (sync and async), so this patches
  httpx.Client.send and httpx.AsyncClient.send, the pattern the team's
  src/llm_call_monitor.py already uses for model calls. Their client files
  stay unchanged.
- pipeline = 'youtube_rapidapi' (the bridge's rows say 'youtube_official');
  pipeline_run_id is NULL, because the YouTube jobs do not set the X
  pipeline's run context.

Inactive when YT_DATA_SOURCE=official: the bridge answers those requests
and logs them itself, so nothing reaches RapidAPI to be logged here.
The request's own headers (which carry the key) are never stored; only the
response headers and the query parameters are.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any

import httpx

try:
    from dotenv import load_dotenv

    load_dotenv()
except Exception:
    pass

LOGGER = logging.getLogger("yt.rapidapi_call_logger")

PIPELINE = "youtube_rapidapi"
RAPID_HOST = (os.getenv("RAPIDAPI_HOST") or "yt-api.p.rapidapi.com").strip()

_remaining_lock = threading.Lock()
_last_remaining: dict[str, int] = {}


def _to_int(val: Any) -> int | None:
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _truncate_params(params: dict[str, Any]) -> dict[str, Any]:
    """As the X logger: long values (continuation tokens) cut to 200 chars."""
    out: dict[str, Any] = {}
    for k, v in params.items():
        if isinstance(v, str) and len(v) > 200:
            out[k] = v[:200] + "...(truncated)"
        else:
            out[k] = v
    return out


def _persist(row: dict[str, Any]) -> None:
    try:
        from src.db_pool import get_bg_connection

        with get_bg_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO rapidapi_call_log (
                        pipeline, pipeline_run_id, endpoint, method, api_host,
                        request_id, status_code,
                        plan_limit, plan_remaining, plan_remaining_before, units_consumed,
                        requests_limit, requests_remaining, reset_seconds,
                        region, response_bytes, duration_ms,
                        params_json, raw_headers
                    ) VALUES (
                        %(pipeline)s, %(pipeline_run_id)s, %(endpoint)s, %(method)s, %(api_host)s,
                        %(request_id)s, %(status_code)s,
                        %(plan_limit)s, %(plan_remaining)s, %(plan_remaining_before)s,
                        %(units_consumed)s,
                        %(requests_limit)s, %(requests_remaining)s, %(reset_seconds)s,
                        %(region)s, %(response_bytes)s, %(duration_ms)s,
                        %(params_json)s, %(raw_headers)s
                    )
                    """,
                    row,
                )
            conn.commit()
    except Exception as exc:  # accounting must never break the call
        LOGGER.warning("yt_rapidapi_call_logger: failed to persist call log row: %s", exc)


def _is_rapid(request: httpx.Request) -> bool:
    try:
        return request.url.host == RAPID_HOST
    except Exception:
        return False


def _base_row(request: httpx.Request, duration_ms: int) -> dict[str, Any]:
    return {
        "pipeline": PIPELINE,
        "pipeline_run_id": None,
        "endpoint": request.url.path,
        "method": request.method,
        "api_host": RAPID_HOST,
        "duration_ms": duration_ms,
        "params_json": json.dumps(_truncate_params(dict(request.url.params))),
    }


def _error_row(request: httpx.Request, duration_ms: int) -> dict[str, Any]:
    row = _base_row(request, duration_ms)
    row.update(
        {
            "request_id": None,
            "status_code": None,
            "plan_limit": None,
            "plan_remaining": None,
            "plan_remaining_before": None,
            "units_consumed": None,
            "requests_limit": None,
            "requests_remaining": None,
            "reset_seconds": None,
            "region": None,
            "response_bytes": None,
            "raw_headers": json.dumps({"_error": "request_exception"}),
        }
    )
    return row


def _response_row(
    request: httpx.Request, response: httpx.Response, duration_ms: int
) -> dict[str, Any]:
    h = response.headers
    plan_limit = _to_int(h.get("x-ratelimit-rapid-free-plans-hard-limit-limit"))
    plan_remaining = _to_int(h.get("x-ratelimit-rapid-free-plans-hard-limit-remaining"))
    reset_seconds = _to_int(
        h.get("x-ratelimit-rapid-free-plans-hard-limit-reset")
        or h.get("x-ratelimit-requests-reset")
    )

    plan_remaining_before: int | None = None
    units_consumed: int | None = None
    if plan_remaining is not None:
        with _remaining_lock:
            plan_remaining_before = _last_remaining.get(RAPID_HOST)
            _last_remaining[RAPID_HOST] = plan_remaining
        if plan_remaining_before is not None:
            delta = plan_remaining_before - plan_remaining
            units_consumed = delta if delta >= 0 else None  # a refill: not derivable

    response_bytes = _to_int(h.get("content-length"))
    if response_bytes is None:
        try:
            response_bytes = len(response.content)
        except Exception:  # a streamed response not yet read
            response_bytes = None

    row = _base_row(request, duration_ms)
    row.update(
        {
            "request_id": h.get("x-rapidapi-request-id"),
            "status_code": response.status_code,
            "plan_limit": plan_limit,
            "plan_remaining": plan_remaining,
            "plan_remaining_before": plan_remaining_before,
            "units_consumed": units_consumed,
            "requests_limit": _to_int(h.get("x-ratelimit-requests-limit")),
            "requests_remaining": _to_int(h.get("x-ratelimit-requests-remaining")),
            "reset_seconds": reset_seconds,
            "region": h.get("x-rapidapi-region"),
            "response_bytes": response_bytes,
            "raw_headers": json.dumps({k.lower(): v for k, v in h.items()}),
        }
    )
    return row


_original_send = httpx.Client.send
_original_async_send = httpx.AsyncClient.send


def _logged_send(self, request: httpx.Request, **kwargs):
    if not _is_rapid(request):
        return _original_send(self, request, **kwargs)
    t0 = time.monotonic()
    try:
        response = _original_send(self, request, **kwargs)
    except Exception:
        _persist(_error_row(request, int((time.monotonic() - t0) * 1000)))
        raise
    _persist(_response_row(request, response, int((time.monotonic() - t0) * 1000)))
    return response


async def _logged_async_send(self, request: httpx.Request, **kwargs):
    if not _is_rapid(request):
        return await _original_async_send(self, request, **kwargs)
    t0 = time.monotonic()
    try:
        response = await _original_async_send(self, request, **kwargs)
    except Exception:
        _persist(_error_row(request, int((time.monotonic() - t0) * 1000)))
        raise
    _persist(_response_row(request, response, int((time.monotonic() - t0) * 1000)))
    return response


ACTIVE = (os.getenv("YT_DATA_SOURCE") or "").strip().lower() != "official"

if ACTIVE and not getattr(httpx.Client.send, "_yt_rapid_logged", False):
    _logged_send._yt_rapid_logged = True  # type: ignore[attr-defined]
    _logged_async_send._yt_rapid_logged = True  # type: ignore[attr-defined]
    httpx.Client.send = _logged_send  # type: ignore[method-assign]
    httpx.AsyncClient.send = _logged_async_send  # type: ignore[method-assign]
