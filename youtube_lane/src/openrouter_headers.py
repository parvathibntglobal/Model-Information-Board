"""
Standard attribution headers for OpenRouter API calls.

Public API:
    is_openrouter_url(url) -> bool
    get_openrouter_headers(caller=None) -> dict[str, str]

This module is intentionally lightweight (stdlib only) so it can be imported
from `llm_call_monitor` and other low-level modules without circular imports.
HTTP-Referer is resolved once at import time; only the stack-walk runs per
call, and only when the URL is actually OpenRouter.
"""

import os
import inspect
from urllib.parse import urlparse
from typing import Optional, Dict, Tuple

# --------------------------------------------------------------------------- #
# Settings/env resolution (mirrors codebase pattern: DB settings -> env -> default)
# --------------------------------------------------------------------------- #
try:
    from src.settings_provider import get_setting_value  # type: ignore
except Exception:  # pragma: no cover - import-time fallback
    get_setting_value = lambda key, default=None: os.getenv(key, default)  # type: ignore

# Resolve once at module load — APP_URL doesn't change at runtime, and this
# function may run on every outbound HTTP request.
_DEFAULT_APP_URL = "https://feedhub.app"
try:
    _APP_URL: str = (
        get_setting_value("APP_URL")
        or os.getenv("APP_URL")
        or _DEFAULT_APP_URL
    )
except Exception:  # pragma: no cover - settings_provider failure at load
    _APP_URL = os.getenv("APP_URL") or _DEFAULT_APP_URL

_APP_NAME_PREFIX = "YTVC"

# Module/path fragments to skip when walking the stack to find the real caller.
# We want to attribute the call to the application module that initiated the
# LLM request, not to the HTTP plumbing or this helper itself.
_SKIP_FRAME_MARKERS: Tuple[str, ...] = (
    "openrouter_headers",
    "llm_call_monitor",
    "llm_usage_tracker",
    "requests/",
    "requests\\",
    "httpx/",
    "httpx\\",
    "urllib3/",
    "urllib3\\",
    "asyncio/",
    "asyncio\\",
    "<frozen",
)

# Per-(filename, lineno) cache of derived caller name. Bounded to ~512 entries;
# cleared wholesale when exceeded (simple LRU-ish, no functools.lru_cache since
# we build the dict key manually from frame info).
_CALLER_CACHE: Dict[Tuple[str, int], str] = {}
_CALLER_CACHE_MAX = 512


def is_openrouter_url(url: str) -> bool:
    """True if the URL targets openrouter.ai.

    Robust hostname check via urlparse — avoids false positives from naive
    substring matching (e.g., a path containing 'openrouter.ai').
    """
    if not url:
        return False
    try:
        host = urlparse(url).hostname
    except Exception:
        return False
    if not host:
        return False
    host = host.lower()
    return host == "openrouter.ai" or host.endswith(".openrouter.ai")


def _frame_should_skip(filename: str) -> bool:
    """True if this frame's file path is plumbing we should skip."""
    if not filename:
        return True
    # Normalize for cross-platform marker matching
    norm = filename.replace("\\", "/")
    for marker in _SKIP_FRAME_MARKERS:
        # Markers already encode '/' vs '\\' for path fragments;
        # for bare module names ('openrouter_headers' etc.) use basename match.
        if "/" in marker or "\\" in marker or marker.startswith("<"):
            if marker.replace("\\", "/") in norm:
                return True
        else:
            base = os.path.basename(filename)
            # Match 'foo' against 'foo.py' / 'foo.pyc'
            if base == f"{marker}.py" or base == f"{marker}.pyc":
                return True
    return False


def _derive_caller_from_stack() -> str:
    """Walk inspect.stack() and return the first non-plumbing module's basename."""
    try:
        stack = inspect.stack()
    except Exception:
        return "unknown"

    for frame_info in stack:
        filename = frame_info.filename or ""
        if _frame_should_skip(filename):
            continue
        # Cache by (filename, lineno) — the call site is stable.
        key = (filename, frame_info.lineno)
        cached = _CALLER_CACHE.get(key)
        if cached is not None:
            return cached

        base = os.path.basename(filename)
        if base.endswith(".py"):
            base = base[:-3]
        elif base.endswith(".pyc"):
            base = base[:-4]
        if not base:
            base = "unknown"

        # Bound the cache; clear wholesale if we exceed the cap.
        if len(_CALLER_CACHE) >= _CALLER_CACHE_MAX:
            _CALLER_CACHE.clear()
        _CALLER_CACHE[key] = base
        return base

    return "unknown"


def get_openrouter_headers(caller: Optional[str] = None) -> Dict[str, str]:
    """Return attribution headers for OpenRouter.

    {"HTTP-Referer": <APP_URL>, "X-Title": "YTVC/<caller>"}

    If `caller` is None, derive it from the stack (skipping this module,
    llm_call_monitor, llm_usage_tracker, and HTTP-library frames).
    """
    if caller is None:
        caller = _derive_caller_from_stack()
    return {
        "HTTP-Referer": _APP_URL,
        "X-Title": f"{_APP_NAME_PREFIX}/{caller}",
    }
