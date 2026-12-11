import os
import time
import asyncio
import json
from typing import Any, Dict, Optional

import httpx
import logging
from pathlib import Path
from datetime import date, timedelta, datetime, timezone
import re
from urllib.parse import unquote
# Optional DB-backed settings resolver (fallback to env if unavailable)
try:
    from src.settings_provider import get_secret as _get_secret  # type: ignore
except Exception:
    def _get_secret(key: str, default: Optional[str] = None) -> Optional[str]:
        val = os.getenv(key)
        return val.strip() if isinstance(val, str) and val.strip() != "" else default


__all__ = [
    "get_channel_details",
    "get_channel_details_sync",
]

# Logger setup with file output to logs/channel_details_rapidapi.log
from src.pipeline_logger import DailyFolderHandler

LOGGER = logging.getLogger("yt.rapidapi_channel")
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
try:
    LOGGER.setLevel(LOG_LEVEL)
except Exception:
    LOGGER.setLevel("INFO")
LOGGER.propagate = False

if not any(isinstance(h, DailyFolderHandler) for h in LOGGER.handlers):
    try:
        fh = DailyFolderHandler("channel_details_rapidapi")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s rapidapi %(message)s"))
        fh.setLevel(LOG_LEVEL)
        LOGGER.addHandler(fh)
    except Exception:
        pass

DEFAULT_HOST = os.getenv("RAPIDAPI_HOST", "yt-api.p.rapidapi.com").strip() or "yt-api.p.rapidapi.com"
# Dedicated channel endpoint; default set to /channel/about (preferred for profile data). Override via RAPIDAPI_CHANNEL_URL if needed.
DEFAULT_URL = os.getenv("RAPIDAPI_CHANNEL_URL", f"https://{DEFAULT_HOST}/channel/about").strip() or f"https://{DEFAULT_HOST}/channel/about"

# Control how many characters of RapidAPI HTTP bodies are logged.
# Set RAPIDAPI_LOG_BODY_MAX_CHARS=0 (or unset) for no truncation; set to a positive int to truncate.
try:
    LOG_BODY_MAX = int(os.getenv("RAPIDAPI_LOG_BODY_MAX_CHARS", "0") or "0")
except Exception:
    LOG_BODY_MAX = 0

def _log_body(text: object) -> str:
    try:
        s = "" if text is None else str(text)
    except Exception:
        try:
            s = repr(text)
        except Exception:
            s = ""
    if LOG_BODY_MAX and LOG_BODY_MAX > 0:
        return s[:LOG_BODY_MAX]
    return s


# ---------------------------
# Channel details JSONL logs (daily) + once-per-process S3 uploader
# Pattern: logs/channel_details_rapidapi/YYYY-MM-DD.jsonl
# Env:
#   - CHANNEL_DETAILS_RAPIDAPI_LOG_DIR (base dir for local JSONL; default logs/channel_details_rapidapi)
#   - S3_CHANNEL_DETAILS_RAPIDAPI_LOGS_PREFIX (S3 prefix; default logs/channel_details_rapidapi)
#   - DELETE_LOCAL_CHANNEL_DETAILS_RAPIDAPI_LOGS (truthy to delete yesterday after upload)
#   - AWS_S3_BUCKET (enable), AWS_REGION/AWS_DEFAULT_REGION (optional)
#   - S3_SET_PUBLIC_READ (truthy to set ACL=public-read)
# ---------------------------
_CD_S3_ATTEMPTED = False


def _channel_details_daily_log_path() -> str:
    day = date.today().isoformat()
    base_dir = (os.getenv("CHANNEL_DETAILS_RAPIDAPI_LOG_DIR") or "logs/channel_details_rapidapi").strip() or "logs/channel_details_rapidapi"
    try:
        Path(base_dir).mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return str(Path(base_dir) / f"{day}.jsonl")


def _maybe_upload_previous_channel_details_log_to_s3() -> None:
    bucket = os.getenv("AWS_S3_BUCKET")
    if not bucket:
        return
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    prefix = (os.getenv("S3_CHANNEL_DETAILS_RAPIDAPI_LOGS_PREFIX", "logs/channel_details_rapidapi") or "logs/channel_details_rapidapi").strip("/")
    local_dir = os.getenv("CHANNEL_DETAILS_RAPIDAPI_LOG_DIR", "logs/channel_details_rapidapi")
    yday = (date.today() - timedelta(days=1)).isoformat()
    local_path = str(Path(local_dir) / f"{yday}.jsonl")
    if not os.path.isfile(local_path):
        return
    s3_key = f"{prefix}/{yday}.jsonl"
    try:
        import boto3  # type: ignore
        s3 = boto3.client("s3", region_name=region) if region else boto3.client("s3")
        extra: Dict[str, Any] = {"ContentType": "application/json"}
        if (os.getenv("S3_SET_PUBLIC_READ", "false").strip().lower() in {"1", "true", "yes", "on"}):
            extra["ACL"] = "public-read"
        with open(local_path, "rb") as fh:
            s3.put_object(Bucket=bucket, Key=s3_key, Body=fh, **extra)
        if (os.getenv("DELETE_LOCAL_CHANNEL_DETAILS_RAPIDAPI_LOGS", "false").strip().lower() in {"1", "true", "yes", "on"}):
            try:
                os.remove(local_path)
            except Exception:
                pass
    except Exception:
        try:
            LOGGER.debug("S3 upload for channel_details_rapidapi daily log failed", exc_info=True)
        except Exception:
            pass


def _channel_details_jsonl_log(obj: Dict[str, Any]) -> None:
    global _CD_S3_ATTEMPTED
    if not _CD_S3_ATTEMPTED:
        try:
            _maybe_upload_previous_channel_details_log_to_s3()
        except Exception:
            pass
        _CD_S3_ATTEMPTED = True
    path = _channel_details_daily_log_path()
    try:
        Path(Path(path).parent).mkdir(parents=True, exist_ok=True)
    except Exception:
        path = Path(path).name
    try:
        rec = obj if isinstance(obj, dict) else {"data": obj}
        if "ts" not in rec:
            rec = {"ts": datetime.now(timezone.utc).isoformat(), **rec}
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        # best-effort only
        pass


def _headers(api_key: str, host: str) -> Dict[str, str]:
    # IMPORTANT: Do not log API key
    return {
        "X-RapidAPI-Key": api_key,
        "X-RapidAPI-Host": host,
        "Content-Type": "application/json",
    }


def _params(channel_id: str, cgeo: Optional[str]) -> Dict[str, str]:
    """
    Build request params for RapidAPI channel endpoints.
    - If the provided identifier is a YouTube handle (starts with '@'), use forUsername=<handle>
    - Otherwise, use id=<UC...>
    Always append cgeo when provided.
    """
    s = (channel_id or "").strip()
    p: Dict[str, str] = {"forUsername": s} if s.startswith("@") else {"id": s}
    if cgeo:
        p["cgeo"] = cgeo
    return p


def _canonicalize_channel_id(raw: str, timeout_sec: float = 10.0) -> str:
    """
    Resolve channel identifier to canonical UC... ID when a handle (@...) or URL is provided.
    - If input already looks like UC..., return as-is.
    - If input is a full URL, try to extract /channel/UC... or a handle and resolve it.
    - If input starts with '@', fetch the YouTube channel page(s) and extract UC id from HTML.
    Fallback to the original input on failure.
    """
    try:
        s = (raw or "").strip()
        if not s:
            return raw
        try:
            s = unquote(s)
        except Exception:
            pass

        # Extract from full URLs
        if s.startswith("http://") or s.startswith("https://"):
            try:
                from urllib.parse import urlparse
                parsed = urlparse(s)
                path = (parsed.path or "").strip("/")
                # Try canonical UC pattern directly
                if "/channel/" in s or path.startswith("channel/"):
                    parts = path.split("/")
                    if "channel" in parts:
                        idx = parts.index("channel")
                        if idx + 1 < len(parts):
                            candidate = parts[idx + 1]
                            if re.match(r"^UC[0-9A-Za-z_-]{22}$", candidate):
                                return candidate
                # If the URL is a handle URL (/@handle...), rewrite s to the handle token for resolution
                if path.startswith("@"):
                    handle = path.split("/")[0]  # e.g., @MiniaturesFX
                    if handle and handle.startswith("@"):
                        s = handle
            except Exception:
                pass

        # Already canonical UC id
        try:
            if re.match(r"^UC[0-9A-Za-z_-]{22}$", s):
                return s
        except Exception:
            pass

        # PORT FIX (team defect #22, 2026-12-11): the youtube.com page fetch
        # below sends a browser User-Agent (our 2026-12-09 decision: no
        # disguise), so a handle is returned as it is and get_channel_details
        # sends it to RapidAPI as forUsername (_params, above) - the team's own
        # path whenever this fetch fails. Checked 2026-12-11: RapidAPI's
        # forUsername answers for 24 of 24 handles in Home run 2 exist and
        # carry the handle asked for (official API, channels.list snippet).
        if isinstance(s, str) and s.startswith("@"):
            return s

        # Resolve @handle -> UC id via YouTube HTML (try a few stable pages)
        if isinstance(s, str) and s.startswith("@"):
            urls = [
                f"https://www.youtube.com/{s}?hl=en",
                f"https://www.youtube.com/{s}/about?hl=en",
                f"https://www.youtube.com/{s}/videos?hl=en",
            ]
            patterns = [
                r'"channelId":"(UC[0-9A-Za-z_-]{22})"',
                r'"externalId":"(UC[0-9A-Za-z_-]{22})"',
                r'"browseId":"(UC[0-9A-Za-z_-]{22})"',
            ]
            try:
                with httpx.Client(timeout=httpx.Timeout(timeout_sec)) as client:
                    headers = {
                        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                        "Accept-Language": "en-US,en;q=0.9",
                    }
                    for url in urls:
                        try:
                            resp = client.get(url, headers=headers)
                        except Exception:
                            continue
                        if resp.status_code != 200:
                            continue
                        text = resp.text or ""
                        if not text:
                            continue
                        for pat in patterns:
                            m = re.search(pat, text)
                            if m:
                                return m.group(1)
            except Exception:
                # Best-effort only
                pass

        return raw
    except Exception:
        return raw


def _result(
    channel_id: str,
    ok: bool,
    *,
    status_code: Optional[int] = None,
    data: Optional[Dict[str, Any]] = None,
    error: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "channel_id": channel_id,
        "ok": ok,
        "status_code": status_code,
        "data": data,
        "error": error,
    }


async def get_channel_details(
    channel_id: str,
    *,
    api_key: Optional[str] = None,
    host: Optional[str] = None,
    url: Optional[str] = None,
    cgeo: Optional[str] = None,
    max_retries: Optional[int] = None,
    backoff_factor: Optional[float] = None,
    timeout_sec: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Fetch channel details from RapidAPI yt-api.p.rapidapi.com.

    Returns:
        {
            "channel_id": str,
            "ok": bool,
            "status_code": Optional[int],
            "data": Optional[dict],   # Full payload from the API when ok=True
            "error": Optional[str],   # Error description when ok=False
        }
    """
    # Resolve config
    api_key_resolved = (
        (api_key or "")
        or (_get_secret("RAPID_API_KEY") or _get_secret("RAPIDAPI_KEY"))
        or os.getenv("RAPID_API_KEY")
        or os.getenv("RAPIDAPI_KEY")
        # Allow test key for local/dev if present
        or os.getenv("RAPIDAPI_TEST_KEY")
        or ""
    ).strip()
    if not api_key_resolved:
        msg = "Missing RapidAPI key"
        LOGGER.error("%s for channel_id=%s", msg, channel_id)
        LOGGER.info("response channel_id=%s attempt=%d status=%s body=%s", channel_id, 1, 401, msg)
        try:
            _channel_details_jsonl_log({
                "event": "no_api_key",
                "channelId": channel_id,
                "attempt": 1,
                "status": 401,
                "message": msg,
            })
        except Exception:
            pass
        return _result(channel_id, False, status_code=401, data=None, error=msg)

    host_resolved = (host or os.getenv("RAPIDAPI_HOST") or DEFAULT_HOST).strip() or DEFAULT_HOST
    url_resolved = (url or os.getenv("RAPIDAPI_CHANNEL_URL") or DEFAULT_URL).strip() or DEFAULT_URL

    try:
        retries = int(max_retries if max_retries is not None else os.getenv("RAPIDAPI_MAX_RETRIES", "3"))
    except Exception:
        retries = 3

    try:
        backoff = float(backoff_factor if backoff_factor is not None else os.getenv("RAPIDAPI_BACKOFF_FACTOR", "1.0"))
    except Exception:
        backoff = 1.0

    try:
        timeout_val = float(timeout_sec if timeout_sec is not None else os.getenv("RAPIDAPI_TIMEOUT_SEC", "30"))
    except Exception:
        timeout_val = 30.0

    # Region selection is env-only. Ignore any explicit cgeo argument and warn.
    try:
        if cgeo is not None and str(cgeo).strip() != "":
            LOGGER.warning("get_channel_details: 'cgeo' argument is ignored; using RAPID_CGEO from environment only")
    except Exception:
        pass
    cgeo_resolved = (os.getenv("RAPID_CGEO", "")).strip() or None

    timeout = httpx.Timeout(timeout_val)
    last_exc: Optional[Exception] = None

    async with httpx.AsyncClient(timeout=timeout) as client:
        for attempt in range(1, max(1, retries) + 1):
            try:
                # Use forUsername for @handles; otherwise resolve/keep UC... id
                ch_raw = (channel_id or "").strip()
                if ch_raw.startswith("@"):
                    resolved_channel_id = ch_raw
                else:
                    resolved_channel_id = _canonicalize_channel_id(ch_raw, timeout_val)

                # Log request (without API key)
                LOGGER.info(
                    "request channel_id=%s attempt=%d url=%s params=%s host=%s",
                    channel_id,
                    attempt,
                    url_resolved,
                    _params(resolved_channel_id, cgeo_resolved),
                    host_resolved,
                )
                try:
                    _channel_details_jsonl_log({
                        "event": "request",
                        "channelId": channel_id,
                        "resolvedId": resolved_channel_id,
                        "attempt": attempt,
                        "url": url_resolved,
                        "params": _params(resolved_channel_id, cgeo_resolved),
                        "host": host_resolved,
                    })
                except Exception:
                    pass

                resp = await client.get(
                    url_resolved,
                    headers=_headers(api_key_resolved, host_resolved),
                    params=_params(resolved_channel_id, cgeo_resolved),
                )
                sc = resp.status_code
                body_preview = _log_body(resp.text) if getattr(resp, "text", None) else ""

                if sc == 200:
                    data = resp.json()
                    # Ensure we include channelId in payload for downstream convenience.
                    # Prefer channelId provided by the API; if absent, fall back to the identifier we used.
                    if isinstance(data, dict) and "channelId" not in data:
                        data["channelId"] = resolved_channel_id or channel_id
                    LOGGER.info("response channel_id=%s attempt=%d status=%s body=%s", channel_id, attempt, sc, body_preview)
                    try:
                        _channel_details_jsonl_log({
                            "event": "response",
                            "channelId": channel_id,
                            "resolvedId": resolved_channel_id,
                            "attempt": attempt,
                            "status": sc,
                            "bodyPreview": body_preview,
                        })
                    except Exception:
                        pass
                    return _result(channel_id, True, status_code=sc, data=data, error=None)

                # 429 handling with Retry-After if provided
                if sc == 429 and attempt < retries:
                    LOGGER.info("response channel_id=%s attempt=%d status=%s body=%s", channel_id, attempt, sc, body_preview)
                    ra = resp.headers.get("Retry-After")
                    wait = None
                    if ra:
                        try:
                            wait = float(ra)
                        except Exception:
                            wait = None
                    if wait is None:
                        wait = backoff * (2 ** (attempt - 1))
                    LOGGER.warning(
                        "429 from RapidAPI for channel %s. Retrying in %.2fs (attempt %d/%d)",
                        channel_id,
                        wait,
                        attempt,
                        retries,
                    )
                    await asyncio.sleep(wait)
                    try:
                        _channel_details_jsonl_log({
                            "event": "throttle",
                            "channelId": channel_id,
                            "resolvedId": resolved_channel_id,
                            "attempt": attempt,
                            "status": sc,
                            "retryInSec": wait,
                        })
                    except Exception:
                        pass
                    continue

                # Retry on server errors
                if sc >= 500 and attempt < retries:
                    LOGGER.info("response channel_id=%s attempt=%d status=%s body=%s", channel_id, attempt, sc, body_preview)
                    wait = backoff * (2 ** (attempt - 1))
                    LOGGER.warning(
                        "Server error %s from RapidAPI for channel %s. Retrying in %.2fs (attempt %d/%d)",
                        sc,
                        channel_id,
                        wait,
                        attempt,
                        retries,
                    )
                    await asyncio.sleep(wait)
                    try:
                        _channel_details_jsonl_log({
                            "event": "retry.server_error",
                            "channelId": channel_id,
                            "resolvedId": resolved_channel_id,
                            "attempt": attempt,
                            "status": sc,
                            "retryInSec": wait,
                        })
                    except Exception:
                        pass
                    continue

                # Give up for client errors or last attempt
                LOGGER.info("response channel_id=%s attempt=%d status=%s body=%s", channel_id, attempt, sc, body_preview)
                text = body_preview
                LOGGER.error("RapidAPI error for channel %s: status=%s body=%s", channel_id, sc, text)
                try:
                    _channel_details_jsonl_log({
                        "event": "error",
                        "channelId": channel_id,
                        "resolvedId": resolved_channel_id,
                        "attempt": attempt,
                        "status": sc,
                        "body": text,
                    })
                except Exception:
                    pass
                return _result(channel_id, False, status_code=sc, data=None, error=f"HTTP {sc}: {text}")

            except (httpx.TimeoutException, httpx.RequestError) as e:
                last_exc = e
                LOGGER.info("response channel_id=%s attempt=%d status=%s body=%s", channel_id, attempt, "request_error", _log_body(str(e)))
                if attempt < retries:
                    wait = backoff * (2 ** (attempt - 1))
                    LOGGER.warning(
                        "RapidAPI request error for channel %s: %s. Retrying in %.2fs (attempt %d/%d)",
                        channel_id,
                        str(e),
                        wait,
                        attempt,
                        retries,
                    )
                    try:
                        _channel_details_jsonl_log({
                            "event": "retry.request_error",
                            "channelId": channel_id,
                            "attempt": attempt,
                            "error": str(e),
                            "retryInSec": wait,
                        })
                    except Exception:
                        pass
                    await asyncio.sleep(wait)
                    continue
                break
            except Exception as e:
                last_exc = e
                LOGGER.exception("Unexpected RapidAPI exception for channel %s: %s", channel_id, str(e))
                LOGGER.info("response channel_id=%s attempt=%d status=%s body=%s", channel_id, attempt, "exception", _log_body(str(e)))
                try:
                    _channel_details_jsonl_log({
                        "event": "exception",
                        "channelId": channel_id,
                        "attempt": attempt,
                        "error": str(e),
                    })
                except Exception:
                    pass
                break

    # All retries exhausted or fatal error
    err = f"Request failed: {str(last_exc) if last_exc else 'unknown error'}"
    LOGGER.info("response channel_id=%s attempt=%d status=%s body=%s", channel_id, attempt, "failed", err)
    try:
        _channel_details_jsonl_log({
            "event": "failed",
            "channelId": channel_id,
            "attempt": attempt,
            "error": err,
        })
    except Exception:
        pass
    return _result(channel_id, False, status_code=None, data=None, error=err)


def get_channel_details_sync(
    channel_id: str,
    *,
    api_key: Optional[str] = None,
    host: Optional[str] = None,
    url: Optional[str] = None,
    cgeo: Optional[str] = None,
    max_retries: Optional[int] = None,
    backoff_factor: Optional[float] = None,
    timeout_sec: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Sync variant of get_channel_details.

    Returns the same structured dict as the async version.
    """
    # Resolve config
    api_key_resolved = (
        (api_key or "")
        or (_get_secret("RAPID_API_KEY") or _get_secret("RAPIDAPI_KEY"))
        or os.getenv("RAPID_API_KEY")
        or os.getenv("RAPIDAPI_KEY")
        # Allow test key for local/dev if present
        or os.getenv("RAPIDAPI_TEST_KEY")
        or ""
    ).strip()
    if not api_key_resolved:
        msg = "Missing RapidAPI key"
        LOGGER.error("%s for channel_id=%s", msg, channel_id)
        LOGGER.info("response channel_id=%s attempt=%d status=%s body=%s", channel_id, 1, 401, msg)
        try:
            _channel_details_jsonl_log({
                "event": "no_api_key",
                "channelId": channel_id,
                "attempt": 1,
                "status": 401,
                "message": msg,
            })
        except Exception:
            pass
        return _result(channel_id, False, status_code=401, data=None, error=msg)

    host_resolved = (host or os.getenv("RAPIDAPI_HOST") or DEFAULT_HOST).strip() or DEFAULT_HOST
    url_resolved = (url or os.getenv("RAPIDAPI_CHANNEL_URL") or DEFAULT_URL).strip() or DEFAULT_URL

    try:
        retries = int(max_retries if max_retries is not None else os.getenv("RAPIDAPI_MAX_RETRIES", "3"))
    except Exception:
        retries = 3

    try:
        backoff = float(backoff_factor if backoff_factor is not None else os.getenv("RAPIDAPI_BACKOFF_FACTOR", "1.0"))
    except Exception:
        backoff = 1.0

    try:
        timeout_val = float(timeout_sec if timeout_sec is not None else os.getenv("RAPIDAPI_TIMEOUT_SEC", "30"))
    except Exception:
        timeout_val = 30.0

    # Region selection is env-only. Ignore any explicit cgeo argument and warn.
    try:
        if cgeo is not None and str(cgeo).strip() != "":
            LOGGER.warning("get_channel_details_sync: 'cgeo' argument is ignored; using RAPID_CGEO from environment only")
    except Exception:
        pass
    cgeo_resolved = (os.getenv("RAPID_CGEO", "")).strip() or None

    # Use forUsername for @handles; otherwise resolve/keep UC... id (sync variant)
    ch_raw = (channel_id or "").strip()
    if ch_raw.startswith("@"):
        resolved_channel_id = ch_raw
    else:
        resolved_channel_id = _canonicalize_channel_id(ch_raw, timeout_val)

    timeout = httpx.Timeout(timeout_val)
    last_exc: Optional[Exception] = None

    with httpx.Client(timeout=timeout) as client:
        for attempt in range(1, max(1, retries) + 1):
            try:
                # Log request (without API key)
                LOGGER.info(
                    "request channel_id=%s attempt=%d url=%s params=%s host=%s",
                    channel_id,
                    attempt,
                    url_resolved,
                    _params(resolved_channel_id, cgeo_resolved),
                    host_resolved,
                )
                try:
                    _channel_details_jsonl_log({
                        "event": "request",
                        "channelId": channel_id,
                        "resolvedId": resolved_channel_id,
                        "attempt": attempt,
                        "url": url_resolved,
                        "params": _params(resolved_channel_id, cgeo_resolved),
                        "host": host_resolved,
                    })
                except Exception:
                    pass

                resp = client.get(
                    url_resolved,
                    headers=_headers(api_key_resolved, host_resolved),
                    params=_params(resolved_channel_id, cgeo_resolved),
                )
                sc = resp.status_code
                body_preview = _log_body(resp.text) if getattr(resp, "text", None) else ""

                if sc == 200:
                    data = resp.json()
                    # Ensure we include channelId in payload for downstream convenience.
                    # Prefer the API-provided channelId; if absent, fall back to the identifier we used.
                    if isinstance(data, dict) and "channelId" not in data:
                        data["channelId"] = resolved_channel_id or channel_id
                    LOGGER.info("response channel_id=%s attempt=%d status=%s body=%s", channel_id, attempt, sc, body_preview)
                    try:
                        _channel_details_jsonl_log({
                            "event": "response",
                            "channelId": channel_id,
                            "resolvedId": resolved_channel_id,
                            "attempt": attempt,
                            "status": sc,
                            "bodyPreview": body_preview,
                        })
                    except Exception:
                        pass
                    return _result(channel_id, True, status_code=sc, data=data, error=None)

                if sc == 429 and attempt < retries:
                    LOGGER.info("response channel_id=%s attempt=%d status=%s body=%s", channel_id, attempt, sc, body_preview)
                    ra = resp.headers.get("Retry-After")
                    wait = None
                    if ra:
                        try:
                            wait = float(ra)
                        except Exception:
                            wait = None
                    if wait is None:
                        wait = backoff * (2 ** (attempt - 1))
                    LOGGER.warning(
                        "429 from RapidAPI for channel %s. Retrying in %.2fs (attempt %d/%d)",
                        channel_id,
                        wait,
                        attempt,
                        retries,
                    )
                    time.sleep(wait)
                    try:
                        _channel_details_jsonl_log({
                            "event": "throttle",
                            "channelId": channel_id,
                            "resolvedId": resolved_channel_id,
                            "attempt": attempt,
                            "status": sc,
                            "retryInSec": wait,
                        })
                    except Exception:
                        pass
                    continue

                if sc >= 500 and attempt < retries:
                    LOGGER.info("response channel_id=%s attempt=%d status=%s body=%s", channel_id, attempt, sc, body_preview)
                    wait = backoff * (2 ** (attempt - 1))
                    LOGGER.warning(
                        "Server error %s from RapidAPI for channel %s. Retrying in %.2fs (attempt %d/%d)",
                        sc,
                        channel_id,
                        wait,
                        attempt,
                        retries,
                    )
                    time.sleep(wait)
                    try:
                        _channel_details_jsonl_log({
                            "event": "retry.server_error",
                            "channelId": channel_id,
                            "resolvedId": resolved_channel_id,
                            "attempt": attempt,
                            "status": sc,
                            "retryInSec": wait,
                        })
                    except Exception:
                        pass
                    continue

                LOGGER.info("response channel_id=%s attempt=%d status=%s body=%s", channel_id, attempt, sc, body_preview)
                text = body_preview
                LOGGER.error("RapidAPI error for channel %s: status=%s body=%s", channel_id, sc, text)
                try:
                    _channel_details_jsonl_log({
                        "event": "error",
                        "channelId": channel_id,
                        "resolvedId": resolved_channel_id,
                        "attempt": attempt,
                        "status": sc,
                        "body": text,
                    })
                except Exception:
                    pass
                return _result(channel_id, False, status_code=sc, data=None, error=f"HTTP {sc}: {text}")

            except (httpx.TimeoutException, httpx.RequestError) as e:
                last_exc = e
                LOGGER.info("response channel_id=%s attempt=%d status=%s body=%s", channel_id, attempt, "request_error", _log_body(str(e)))
                if attempt < retries:
                    wait = backoff * (2 ** (attempt - 1))
                    LOGGER.warning(
                        "RapidAPI request error for channel %s: %s. Retrying in %.2fs (attempt %d/%d)",
                        channel_id,
                        str(e),
                        wait,
                        attempt,
                        retries,
                    )
                    try:
                        _channel_details_jsonl_log({
                            "event": "retry.request_error",
                            "channelId": channel_id,
                            "attempt": attempt,
                            "error": str(e),
                            "retryInSec": wait,
                        })
                    except Exception:
                        pass
                    time.sleep(wait)
                    continue
                break
            except Exception as e:
                last_exc = e
                LOGGER.exception("Unexpected RapidAPI exception for channel %s: %s", channel_id, str(e))
                LOGGER.info("response channel_id=%s attempt=%d status=%s body=%s", channel_id, attempt, "exception", _log_body(str(e)))
                try:
                    _channel_details_jsonl_log({
                        "event": "exception",
                        "channelId": channel_id,
                        "attempt": attempt,
                        "error": str(e),
                    })
                except Exception:
                    pass
                break

    err = f"Request failed: {str(last_exc) if last_exc else 'unknown error'}"
    LOGGER.info("response channel_id=%s attempt=%d status=%s body=%s", channel_id, attempt, "failed", err)
    try:
        _channel_details_jsonl_log({
            "event": "failed",
            "channelId": channel_id,
            "attempt": attempt,
            "error": err,
        })
    except Exception:
        pass
    return _result(channel_id, False, status_code=None, data=None, error=err)
