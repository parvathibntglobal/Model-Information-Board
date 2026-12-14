"""
LLM Call Monitor — automatic interception of ALL LLM API calls.
================================================================
Monkey-patches ``requests.Session.send`` to intercept every HTTP request
targeting known LLM endpoints (OpenRouter, OpenAI, etc.) and logs:

- API provider (openrouter / openai / etc.)
- Model name
- First ~3 lines of the prompt (truncated to 500 chars)
- Input / output token counts
- Generation / completion ID
- HTTP status + latency

**Setup**: import once at app startup (e.g. in internal_api.py)::

    import src.llm_call_monitor  # noqa: F401  — activates monkey-patch

Writes to the same ``llm_usage_log`` table used by llm_usage_tracker.py.
The manual ``track_llm_usage()`` calls in each module still work fine — they
will produce a second row, which can be distinguished by ``step_label``:
auto-intercepted rows use ``step_label = 'auto'``.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse

import requests

logger = logging.getLogger("yt.llm_call_monitor")

# ---------------------------------------------------------------------------
# Which hosts / paths count as LLM endpoints?
# ---------------------------------------------------------------------------
_LLM_ENDPOINTS: list[Tuple[str, str]] = [
    # (host substring, source label)
    ("openrouter.ai", "openrouter"),
    ("api.openai.com", "openai"),
    ("api.anthropic.com", "anthropic"),
    ("generativelanguage.googleapis.com", "google"),
]


def _inject_openrouter_headers(headers_obj, url: str) -> None:
    """
    Mutate headers_obj in-place to add HTTP-Referer / X-Title for OpenRouter calls.
    No-op for non-OpenRouter URLs. Never overwrites a header the caller already set.

    Works for both ``requests`` (CaseInsensitiveDict) and ``httpx`` (httpx.Headers) —
    both behave like case-insensitive mappings supporting ``in`` and ``__setitem__``.
    """
    try:
        from src.openrouter_headers import is_openrouter_url, get_openrouter_headers
        if not is_openrouter_url(url):
            return
        extras = get_openrouter_headers() or {}
        for key, value in extras.items():
            try:
                if key not in headers_obj:
                    headers_obj[key] = value
            except Exception:
                # Some header objects may raise on contains-check for odd keys;
                # skip silently rather than break the request.
                continue
    except Exception:
        # Header injection must never break a request.
        return


def _match_llm_endpoint(url: str) -> Optional[str]:
    """Return source label if *url* hits a known LLM chat/completions endpoint."""
    try:
        parsed = urlparse(url)
        host = parsed.hostname or ""
    except Exception:
        return None
    for host_substr, label in _LLM_ENDPOINTS:
        if host_substr in host:
            # Only intercept chat completion POSTs (not auth / billing / etc.)
            path = parsed.path or ""
            if "completions" in path or "generate" in path or "messages" in path:
                return label
    return None


# ---------------------------------------------------------------------------
# Extract useful fields from the request body
# ---------------------------------------------------------------------------

def _extract_request_info(body: Optional[bytes]) -> Dict[str, Any]:
    """Pull model + prompt preview from the JSON request body."""
    info: Dict[str, Any] = {"model": None, "prompt_preview": None}
    if not body:
        return info
    try:
        data = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return info

    info["model"] = data.get("model") or None

    # Build a prompt preview from the messages array
    messages = data.get("messages") or []
    preview_lines: list[str] = []
    for msg in messages:
        role = msg.get("role", "?")
        content = msg.get("content", "")
        if not isinstance(content, str):
            content = str(content)[:200]
        # Take first 3 lines of each message's content
        first_lines = content.strip().split("\n", 3)[:3]
        snippet = " | ".join(line.strip() for line in first_lines if line.strip())
        if snippet:
            preview_lines.append(f"[{role}] {snippet}")
        if len(preview_lines) >= 3:
            break

    if preview_lines:
        preview = "\n".join(preview_lines)
        info["prompt_preview"] = preview[:500]

    return info


# ---------------------------------------------------------------------------
# Extract useful fields from the response body
# ---------------------------------------------------------------------------

def _extract_response_info(resp_body: Optional[bytes]) -> Dict[str, Any]:
    """Pull tokens, generation_id, cost from the JSON response body."""
    info: Dict[str, Any] = {
        "prompt_tokens": None,
        "completion_tokens": None,
        "total_tokens": None,
        "generation_id": None,
        "cost_usd": None,
    }
    if not resp_body:
        return info
    try:
        data = json.loads(resp_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return info

    usage = data.get("usage") or {}
    info["prompt_tokens"] = usage.get("prompt_tokens")
    info["completion_tokens"] = usage.get("completion_tokens")
    info["total_tokens"] = usage.get("total_tokens")
    info["generation_id"] = data.get("id")
    cost = usage.get("total_cost")
    if cost is None and (info["prompt_tokens"] or info["completion_tokens"]):
        try:
            from src.llm_usage_tracker import _estimate_cost
            cost = _estimate_cost(
                data.get("model") or "",
                info["prompt_tokens"] or 0,
                info["completion_tokens"] or 0,
            )
        except Exception:
            pass
    info["cost_usd"] = cost
    return info


# ---------------------------------------------------------------------------
# Persist to DB (fire-and-forget in a daemon thread)
# ---------------------------------------------------------------------------

def _persist(
    source: str,
    model: Optional[str],
    prompt_preview: Optional[str],
    prompt_tokens: Optional[int],
    completion_tokens: Optional[int],
    total_tokens: Optional[int],
    generation_id: Optional[str],
    latency_ms: int,
    http_status: int,
    cost_usd: Optional[float],
    error: Optional[str],
) -> None:
    """
    Upsert one row into llm_usage_log. Runs in a background thread.

    Uses generation_id as the dedup key:
    - Auto-monitor inserts first with prompt_preview, tokens, latency.
    - If the manual track_llm_usage() fires later with the same
      generation_id, it merges query_id / module / step_label into
      the existing row (see llm_usage_tracker.py changes).
    - If generation_id is NULL, always plain INSERT (no conflict possible
      because the unique index excludes NULLs).
    """
    try:
        from src.db_pool import get_bg_connection
        with get_bg_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO llm_usage_log
                        (source, module, step_label, model,
                         prompt_tokens, completion_tokens, total_tokens,
                         latency_ms, http_status, error,
                         cost_usd, prompt_preview, generation_id)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (generation_id) WHERE generation_id IS NOT NULL
                    DO UPDATE SET
                        prompt_preview    = COALESCE(EXCLUDED.prompt_preview, llm_usage_log.prompt_preview),
                        prompt_tokens     = COALESCE(EXCLUDED.prompt_tokens, llm_usage_log.prompt_tokens),
                        completion_tokens = COALESCE(EXCLUDED.completion_tokens, llm_usage_log.completion_tokens),
                        total_tokens      = COALESCE(EXCLUDED.total_tokens, llm_usage_log.total_tokens),
                        latency_ms        = COALESCE(EXCLUDED.latency_ms, llm_usage_log.latency_ms),
                        http_status       = COALESCE(EXCLUDED.http_status, llm_usage_log.http_status),
                        cost_usd          = COALESCE(EXCLUDED.cost_usd, llm_usage_log.cost_usd),
                        error             = COALESCE(EXCLUDED.error, llm_usage_log.error)
                    """,
                    (
                        source, "auto_monitor", "auto", model,
                        prompt_tokens, completion_tokens, total_tokens,
                        latency_ms, http_status, error,
                        cost_usd, prompt_preview, generation_id,
                    ),
                )
            conn.commit()
    except Exception as exc:
        logger.debug("llm_call_monitor: persist failed: %s", exc)


# ---------------------------------------------------------------------------
# Monkey-patch requests.Session.send
# ---------------------------------------------------------------------------

_original_send = requests.Session.send


def _patched_send(self, request: requests.PreparedRequest, **kwargs):
    """Intercept requests.Session.send for LLM endpoints."""
    # Always attempt OpenRouter header injection first (covers GET /api/v1/generation
    # for cost lookups, embeddings POSTs, etc. — not just chat-completions).
    try:
        _inject_openrouter_headers(request.headers, request.url or "")
    except Exception:
        pass

    source = _match_llm_endpoint(request.url or "")
    if source is None or request.method != "POST":
        # Not an LLM call — pass through unchanged
        return _original_send(self, request, **kwargs)

    # ── Capture request body ──
    req_info = _extract_request_info(
        request.body if isinstance(request.body, bytes)
        else (request.body.encode("utf-8") if isinstance(request.body, str) else None)
    )

    # ── Time the call ──
    t0 = time.time()
    error_msg = None
    try:
        response = _original_send(self, request, **kwargs)
    except Exception as exc:
        elapsed_ms = int((time.time() - t0) * 1000)
        error_msg = str(exc)[:500]
        threading.Thread(
            target=_persist,
            kwargs=dict(
                source=source,
                model=req_info.get("model"),
                prompt_preview=req_info.get("prompt_preview"),
                prompt_tokens=None,
                completion_tokens=None,
                total_tokens=None,
                generation_id=None,
                latency_ms=elapsed_ms,
                http_status=0,
                cost_usd=None,
                error=error_msg,
            ),
            daemon=True,
        ).start()
        raise

    elapsed_ms = int((time.time() - t0) * 1000)

    # ── Capture response body (read + rewind) ──
    resp_body = None
    try:
        resp_body = response.content  # already buffered by requests
    except Exception:
        pass

    resp_info = _extract_response_info(resp_body)

    if response.status_code >= 400:
        error_msg = f"HTTP {response.status_code}"

    # ── Log async ──
    threading.Thread(
        target=_persist,
        kwargs=dict(
            source=source,
            model=req_info.get("model"),
            prompt_preview=req_info.get("prompt_preview"),
            prompt_tokens=resp_info.get("prompt_tokens"),
            completion_tokens=resp_info.get("completion_tokens"),
            total_tokens=resp_info.get("total_tokens"),
            generation_id=resp_info.get("generation_id"),
            latency_ms=elapsed_ms,
            http_status=response.status_code,
            cost_usd=resp_info.get("cost_usd"),
            error=error_msg,
        ),
        daemon=True,
    ).start()

    return response


# Apply the patch once on import
requests.Session.send = _patched_send  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Monkey-patch httpx.Client.send + httpx.AsyncClient.send
# (covers AI PIS / X embedding code that uses httpx directly, plus the
# httpx-based transport inside the OpenAI SDK as a belt-and-braces measure.)
# ---------------------------------------------------------------------------
import httpx as _httpx

_original_httpx_send = _httpx.Client.send
_original_httpx_async_send = _httpx.AsyncClient.send


def _httpx_request_body_bytes(request) -> Optional[bytes]:
    """Best-effort extraction of an httpx request body as bytes for parsing."""
    try:
        body = getattr(request, "content", None)
        if isinstance(body, bytes):
            return body
        if isinstance(body, str):
            return body.encode("utf-8")
    except Exception:
        pass
    return None


def _httpx_response_body_bytes(response) -> Optional[bytes]:
    """Best-effort sync read of an httpx response body."""
    try:
        # If the response has already been read, .content is cheap.
        return response.content
    except Exception:
        try:
            return response.read()
        except Exception:
            return None


def _patched_httpx_send(self, request, **kwargs):
    """Intercept httpx.Client.send for LLM endpoints (sync)."""
    url_str = ""
    try:
        url_str = str(request.url) if request.url is not None else ""
    except Exception:
        url_str = ""

    # Always attempt header injection first.
    try:
        _inject_openrouter_headers(request.headers, url_str)
    except Exception:
        pass

    source = _match_llm_endpoint(url_str)
    if source is None or request.method != "POST":
        return _original_httpx_send(self, request, **kwargs)

    # ── Capture request body ──
    req_info = _extract_request_info(_httpx_request_body_bytes(request))

    # ── Time the call ──
    t0 = time.time()
    try:
        response = _original_httpx_send(self, request, **kwargs)
    except Exception as exc:
        elapsed_ms = int((time.time() - t0) * 1000)
        threading.Thread(
            target=_persist,
            kwargs=dict(
                source=source,
                model=req_info.get("model"),
                prompt_preview=req_info.get("prompt_preview"),
                prompt_tokens=None,
                completion_tokens=None,
                total_tokens=None,
                generation_id=None,
                latency_ms=elapsed_ms,
                http_status=0,
                cost_usd=None,
                error=str(exc)[:500],
            ),
            daemon=True,
        ).start()
        raise

    elapsed_ms = int((time.time() - t0) * 1000)

    # ── Capture response body (best-effort; never break streaming) ──
    resp_body = None
    try:
        resp_body = _httpx_response_body_bytes(response)
    except Exception:
        resp_body = None

    resp_info = _extract_response_info(resp_body)

    error_msg = None
    try:
        if response.status_code >= 400:
            error_msg = f"HTTP {response.status_code}"
    except Exception:
        pass

    threading.Thread(
        target=_persist,
        kwargs=dict(
            source=source,
            model=req_info.get("model"),
            prompt_preview=req_info.get("prompt_preview"),
            prompt_tokens=resp_info.get("prompt_tokens"),
            completion_tokens=resp_info.get("completion_tokens"),
            total_tokens=resp_info.get("total_tokens"),
            generation_id=resp_info.get("generation_id"),
            latency_ms=elapsed_ms,
            http_status=getattr(response, "status_code", 0) or 0,
            cost_usd=resp_info.get("cost_usd"),
            error=error_msg,
        ),
        daemon=True,
    ).start()

    return response


async def _patched_httpx_async_send(self, request, **kwargs):
    """Intercept httpx.AsyncClient.send for LLM endpoints (async)."""
    url_str = ""
    try:
        url_str = str(request.url) if request.url is not None else ""
    except Exception:
        url_str = ""

    # Always attempt header injection first.
    try:
        _inject_openrouter_headers(request.headers, url_str)
    except Exception:
        pass

    source = _match_llm_endpoint(url_str)
    if source is None or request.method != "POST":
        return await _original_httpx_async_send(self, request, **kwargs)

    # ── Capture request body ──
    req_info = _extract_request_info(_httpx_request_body_bytes(request))

    # ── Time the call ──
    t0 = time.time()
    try:
        response = await _original_httpx_async_send(self, request, **kwargs)
    except Exception as exc:
        elapsed_ms = int((time.time() - t0) * 1000)
        threading.Thread(
            target=_persist,
            kwargs=dict(
                source=source,
                model=req_info.get("model"),
                prompt_preview=req_info.get("prompt_preview"),
                prompt_tokens=None,
                completion_tokens=None,
                total_tokens=None,
                generation_id=None,
                latency_ms=elapsed_ms,
                http_status=0,
                cost_usd=None,
                error=str(exc)[:500],
            ),
            daemon=True,
        ).start()
        raise

    elapsed_ms = int((time.time() - t0) * 1000)

    # ── Capture response body (best-effort, async aread) ──
    resp_body = None
    try:
        # If already read (non-streaming), .content is available;
        # otherwise pull it via aread().
        try:
            resp_body = response.content
        except Exception:
            resp_body = None
        if resp_body is None:
            try:
                resp_body = await response.aread()
            except Exception:
                resp_body = None
    except Exception:
        resp_body = None

    resp_info = _extract_response_info(resp_body)

    error_msg = None
    try:
        if response.status_code >= 400:
            error_msg = f"HTTP {response.status_code}"
    except Exception:
        pass

    threading.Thread(
        target=_persist,
        kwargs=dict(
            source=source,
            model=req_info.get("model"),
            prompt_preview=req_info.get("prompt_preview"),
            prompt_tokens=resp_info.get("prompt_tokens"),
            completion_tokens=resp_info.get("completion_tokens"),
            total_tokens=resp_info.get("total_tokens"),
            generation_id=resp_info.get("generation_id"),
            latency_ms=elapsed_ms,
            http_status=getattr(response, "status_code", 0) or 0,
            cost_usd=resp_info.get("cost_usd"),
            error=error_msg,
        ),
        daemon=True,
    ).start()

    return response


# Apply the httpx patches once on import
_httpx.Client.send = _patched_httpx_send  # type: ignore[assignment]
_httpx.AsyncClient.send = _patched_httpx_async_send  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# OpenAI SDK patch (uses httpx internally, but we patch at the SDK level)
# ---------------------------------------------------------------------------

_openai_patched = False


def patch_openai_sdk():
    """
    Patch ``openai.OpenAI`` so that every ``client.chat.completions.create()``
    is automatically logged. Call once after ``import openai``.

    Safe to call multiple times — only patches once.
    """
    global _openai_patched
    if _openai_patched:
        return
    try:
        import openai
    except ImportError:
        return

    _original_create = openai.resources.chat.completions.Completions.create

    def _patched_create(self_inner, *args, **kwargs):
        messages = kwargs.get("messages") or (args[0] if args else [])
        model = kwargs.get("model") or (args[1] if len(args) > 1 else None)

        # Build prompt preview
        preview_lines: list[str] = []
        for msg in (messages or [])[:3]:
            role = msg.get("role", "?") if isinstance(msg, dict) else "?"
            content = msg.get("content", "") if isinstance(msg, dict) else str(msg)
            if not isinstance(content, str):
                content = str(content)[:200]
            first_lines = content.strip().split("\n", 3)[:3]
            snippet = " | ".join(line.strip() for line in first_lines if line.strip())
            if snippet:
                preview_lines.append(f"[{role}] {snippet}")
        prompt_preview = "\n".join(preview_lines)[:500] or None

        t0 = time.time()
        error_msg = None
        try:
            result = _original_create(self_inner, *args, **kwargs)
        except Exception as exc:
            elapsed_ms = int((time.time() - t0) * 1000)
            threading.Thread(
                target=_persist,
                kwargs=dict(
                    source="openai",
                    model=str(model) if model else None,
                    prompt_preview=prompt_preview,
                    prompt_tokens=None,
                    completion_tokens=None,
                    total_tokens=None,
                    generation_id=None,
                    latency_ms=elapsed_ms,
                    http_status=0,
                    cost_usd=None,
                    error=str(exc)[:500],
                ),
                daemon=True,
            ).start()
            raise

        elapsed_ms = int((time.time() - t0) * 1000)

        # Extract usage from the SDK response object
        usage = getattr(result, "usage", None)
        prompt_tokens = getattr(usage, "prompt_tokens", None) if usage else None
        completion_tokens = getattr(usage, "completion_tokens", None) if usage else None
        total_tokens = getattr(usage, "total_tokens", None) if usage else None
        generation_id = getattr(result, "id", None)

        if hasattr(result, "status_code"):
            http_status = result.status_code
        else:
            http_status = 200  # SDK raises on non-200

        threading.Thread(
            target=_persist,
            kwargs=dict(
                source="openai",
                model=str(model) if model else None,
                prompt_preview=prompt_preview,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                generation_id=generation_id,
                latency_ms=elapsed_ms,
                http_status=http_status,
                cost_usd=None,
                error=error_msg,
            ),
            daemon=True,
        ).start()

        return result

    openai.resources.chat.completions.Completions.create = _patched_create  # type: ignore[assignment]
    _openai_patched = True


# ---------------------------------------------------------------------------
# Lazy OpenAI patch: hook into the import system so we catch openai
# even when it's imported after this module.
# ---------------------------------------------------------------------------
import importlib
import sys


class _OpenAIImportHook:
    """Post-import hook: patches the OpenAI SDK the first time it's loaded."""

    def find_module(self, fullname, path=None):
        if fullname == "openai" and not _openai_patched:
            return self  # claim we can handle it
        return None

    def load_module(self, fullname):
        # Remove ourselves to avoid recursion, let the real import happen
        if self in sys.meta_path:
            sys.meta_path.remove(self)
        mod = importlib.import_module(fullname)
        patch_openai_sdk()
        return mod


# If openai is already imported, patch now; otherwise install the hook
if "openai" in sys.modules:
    patch_openai_sdk()
else:
    sys.meta_path.insert(0, _OpenAIImportHook())

logger.info("llm_call_monitor: active — intercepting requests + httpx for %s",
            [e[0] for e in _LLM_ENDPOINTS])
