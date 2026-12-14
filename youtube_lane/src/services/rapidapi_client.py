import os
import time
import asyncio
import json
from typing import Any, Dict, List, Optional, Sequence

import httpx
import logging
from pathlib import Path
from datetime import date, timedelta, datetime, timezone

# Optional DB-backed settings resolver (fallback to env if unavailable)
try:
    from src.settings_provider import get_secret as _get_secret  # type: ignore
except Exception:
    def _get_secret(key: str, default: Optional[str] = None) -> Optional[str]:
        val = os.getenv(key)
        return val.strip() if isinstance(val, str) and val.strip() != "" else default

__all__ = [
    "RapidAPIClient",
    "get_videos_details",
    "get_videos_details_sync",
]

# Logger setup with daily file output to logs/video_details_rapidapi/{YYYY-MM-DD}.log
from src.pipeline_logger import DailyFolderHandler

LOGGER = logging.getLogger("yt.rapidapi_client")
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
try:
    LOGGER.setLevel(LOG_LEVEL)
except Exception:
    LOGGER.setLevel("INFO")
LOGGER.propagate = False

if not any(isinstance(h, DailyFolderHandler) for h in LOGGER.handlers):
    try:
        fh = DailyFolderHandler("video_details_rapidapi")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s rapidapi %(message)s"))
        fh.setLevel(LOG_LEVEL)
        LOGGER.addHandler(fh)
    except Exception:
        pass

DEFAULT_HOST = os.getenv("RAPIDAPI_HOST", "yt-api.p.rapidapi.com").strip() or "yt-api.p.rapidapi.com"
DEFAULT_URL = os.getenv("RAPIDAPI_METADATA_URL", f"https://{DEFAULT_HOST}/video/info").strip() or f"https://{DEFAULT_HOST}/video/info"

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
# Video details JSONL logs (daily) + once-per-process S3 uploader
# Pattern: logs/video_details_rapidapi/YYYY-MM-DD.jsonl
# Env:
#   - VIDEO_DETAILS_RAPIDAPI_LOG_DIR (base dir for local JSONL; default logs/video_details_rapidapi)
#   - S3_VIDEO_DETAILS_RAPIDAPI_LOGS_PREFIX (S3 prefix; default logs/video_details_rapidapi)
#   - DELETE_LOCAL_VIDEO_DETAILS_RAPIDAPI_LOGS (truthy to delete yesterday after upload)
#   - AWS_S3_BUCKET (enable), AWS_REGION/AWS_DEFAULT_REGION (optional)
#   - S3_SET_PUBLIC_READ (truthy to set ACL=public-read)
# ---------------------------
_VD_S3_ATTEMPTED = False


def _video_details_daily_log_path() -> str:
    day = date.today().isoformat()
    base_dir = (os.getenv("VIDEO_DETAILS_RAPIDAPI_LOG_DIR") or "logs/video_details_rapidapi").strip() or "logs/video_details_rapidapi"
    try:
        Path(base_dir).mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return str(Path(base_dir) / f"{day}.jsonl")


def _maybe_upload_previous_video_details_log_to_s3() -> None:
    bucket = os.getenv("AWS_S3_BUCKET")
    if not bucket:
        return
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    prefix = (os.getenv("S3_VIDEO_DETAILS_RAPIDAPI_LOGS_PREFIX", "logs/video_details_rapidapi") or "logs/video_details_rapidapi").strip("/")
    local_dir = os.getenv("VIDEO_DETAILS_RAPIDAPI_LOG_DIR", "logs/video_details_rapidapi")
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
        if (os.getenv("DELETE_LOCAL_VIDEO_DETAILS_RAPIDAPI_LOGS", "false").strip().lower() in {"1", "true", "yes", "on"}):
            try:
                os.remove(local_path)
            except Exception:
                pass
    except Exception:
        try:
            LOGGER.debug("S3 upload for video_details_rapidapi daily log failed", exc_info=True)
        except Exception:
            pass


def _video_details_jsonl_log(obj: Dict[str, Any]) -> None:
    global _VD_S3_ATTEMPTED
    if not _VD_S3_ATTEMPTED:
        try:
            _maybe_upload_previous_video_details_log_to_s3()
        except Exception:
            pass
        _VD_S3_ATTEMPTED = True
    path = _video_details_daily_log_path()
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


class RapidAPIClient:
    """
    Independent RapidAPI client for fetching YouTube video metadata via the yt-api.p.rapidapi.com service.

    Features:
    - Works standalone (no project-internal imports).
    - Async and Sync interfaces.
    - Bounded concurrency for async batch calls.
    - Retry with exponential backoff and 429 handling (Retry-After honored).
    - Returns a list of result dicts aligned to the input order.
    - Does not throw on per-item failure; embeds error info per item.

    Environment variables (env-sourced only for region selection):
    - RAPID_API_KEY or RAPIDAPI_KEY: API Key
    - RAPIDAPI_HOST: default yt-api.p.rapidapi.com
    - RAPIDAPI_METADATA_URL: full URL, default https://yt-api.p.rapidapi.com/video/info
    - RAPID_CGEO: region code, e.g., IN/US/DE (optional)
    - RAPIDAPI_MAX_RETRIES: default 3
    - RAPIDAPI_BACKOFF_FACTOR: default 1.0 (seconds)
    - RAPIDAPI_CONCURRENCY: default 5
    - RAPIDAPI_TIMEOUT_SEC: default 30
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        host: Optional[str] = None,
        url: Optional[str] = None,
        *,
        cgeo: Optional[str] = None,
        max_retries: Optional[int] = None,
        backoff_factor: Optional[float] = None,
        concurrency: Optional[int] = None,
        timeout_sec: Optional[float] = None,
    ) -> None:
        # API key resolution: ctor param -> DB settings -> env
        self.api_key = (
            (api_key or "")
            or (_get_secret("RAPID_API_KEY") or _get_secret("RAPIDAPI_KEY"))
            or os.getenv("RAPID_API_KEY")
            or os.getenv("RAPIDAPI_KEY")
            or ""
        ).strip()
        if not self.api_key:
            LOGGER.warning("RapidAPI key not set. Provide RAPID_API_KEY in DB settings or set RAPID_API_KEY/RAPIDAPI_KEY env")

        # Endpoint/Host
        self.host = (host or os.getenv("RAPIDAPI_HOST") or DEFAULT_HOST).strip() or DEFAULT_HOST
        self.url = (url or os.getenv("RAPIDAPI_METADATA_URL") or DEFAULT_URL).strip() or DEFAULT_URL

        # Request options
        try:
            self.max_retries = int(max_retries if max_retries is not None else os.getenv("RAPIDAPI_MAX_RETRIES", "3"))
        except Exception:
            self.max_retries = 3

        try:
            self.backoff_factor = float(
                backoff_factor if backoff_factor is not None else os.getenv("RAPIDAPI_BACKOFF_FACTOR", "1.0")
            )
        except Exception:
            self.backoff_factor = 1.0

        try:
            self.concurrency = int(concurrency if concurrency is not None else os.getenv("RAPIDAPI_CONCURRENCY", "5"))
        except Exception:
            self.concurrency = 5

        try:
            self.timeout_sec = float(
                timeout_sec if timeout_sec is not None else os.getenv("RAPIDAPI_TIMEOUT_SEC", "30")
            )
        except Exception:
            self.timeout_sec = 30.0

        # Optional region selection to influence geolocation edge
        # NOTE: cgeo is now env-only. Any explicit constructor argument is ignored.
        try:
            if cgeo is not None and str(cgeo).strip() != "":
                LOGGER.warning("RapidAPIClient: 'cgeo' argument is ignored; using RAPID_CGEO from environment only")
        except Exception:
            pass
        self.cgeo = (os.getenv("RAPID_CGEO", "")).strip() or None

    # ---------- Shared helpers ----------

    def _headers(self) -> Dict[str, str]:
        # IMPORTANT: Do not log API key
        return {
            "X-RapidAPI-Key": self.api_key,
            "X-RapidAPI-Host": self.host,
            "Content-Type": "application/json",
        }

    def _params(self, video_id: str) -> Dict[str, str]:
        p = {"id": video_id}
        if self.cgeo:
            p["cgeo"] = self.cgeo
        return p

    @staticmethod
    def _result(
        video_id: str,
        ok: bool,
        *,
        status_code: Optional[int] = None,
        data: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
    ) -> Dict[str, Any]:
        return {
            "video_id": video_id,
            "ok": ok,
            "status_code": status_code,
            "data": data,
            "error": error,
        }

    # ---------- Async implementation ----------

    async def _fetch_one_async(self, client: httpx.AsyncClient, video_id: str) -> Dict[str, Any]:
        # Missing key short-circuit
        if not self.api_key:
            msg = "Missing RapidAPI key"
            LOGGER.error("%s for video_id=%s", msg, video_id)
            # Log as a response too (to satisfy input/response logging)
            LOGGER.info("response video_id=%s attempt=%d status=%s body=%s", video_id, 1, 401, msg)
            try:
                _video_details_jsonl_log({
                    "event": "no_api_key",
                    "videoId": video_id,
                    "attempt": 1,
                    "status": 401,
                    "message": msg,
                })
            except Exception:
                pass
            return self._result(video_id, False, status_code=401, data=None, error=msg)

        last_exc: Optional[Exception] = None
        for attempt in range(1, max(1, self.max_retries) + 1):
            try:
                # Log request (without API key)
                LOGGER.info(
                    "request video_id=%s attempt=%d url=%s params=%s host=%s",
                    video_id,
                    attempt,
                    self.url,
                    self._params(video_id),
                    self.host,
                )
                try:
                    _video_details_jsonl_log({
                        "event": "request",
                        "videoId": video_id,
                        "attempt": attempt,
                        "url": self.url,
                        "params": self._params(video_id),
                        "host": self.host,
                    })
                except Exception:
                    pass

                resp = await client.get(self.url, headers=self._headers(), params=self._params(video_id))
                sc = resp.status_code
                body_preview = _log_body(resp.text) if getattr(resp, "text", None) else ""

                if sc == 200:
                    data = resp.json()
                    # ensure we include video_id in payload for downstream convenience
                    if isinstance(data, dict) and "videoId" not in data:
                        data["videoId"] = video_id
                    # Log response
                    LOGGER.info("response video_id=%s attempt=%d status=%s body=%s", video_id, attempt, sc, body_preview)
                    try:
                        _video_details_jsonl_log({
                            "event": "response",
                            "videoId": video_id,
                            "attempt": attempt,
                            "status": sc,
                            "bodyPreview": body_preview,
                        })
                    except Exception:
                        pass
                    return self._result(video_id, True, status_code=sc, data=data, error=None)

                # 429 handling with Retry-After if provided
                if sc == 429 and attempt < self.max_retries:
                    LOGGER.info("response video_id=%s attempt=%d status=%s body=%s", video_id, attempt, sc, body_preview)
                    ra = resp.headers.get("Retry-After")
                    wait = None
                    if ra:
                        try:
                            wait = float(ra)
                        except Exception:
                            wait = None
                    if wait is None:
                        wait = self.backoff_factor * (2 ** (attempt - 1))
                    LOGGER.warning(
                        "429 from RapidAPI for %s. Retrying in %.2fs (attempt %d/%d)",
                        video_id,
                        wait,
                        attempt,
                        self.max_retries,
                    )
                    await asyncio.sleep(wait)
                    try:
                        _video_details_jsonl_log({
                            "event": "throttle",
                            "videoId": video_id,
                            "attempt": attempt,
                            "status": sc,
                            "retryInSec": wait,
                        })
                    except Exception:
                        pass
                    continue

                # Other non-200: decide retry or not
                if sc >= 500 and attempt < self.max_retries:
                    LOGGER.info("response video_id=%s attempt=%d status=%s body=%s", video_id, attempt, sc, body_preview)
                    wait = self.backoff_factor * (2 ** (attempt - 1))
                    LOGGER.warning(
                        "Server error %s from RapidAPI for %s. Retrying in %.2fs (attempt %d/%d)",
                        sc,
                        video_id,
                        wait,
                        attempt,
                        self.max_retries,
                    )
                    await asyncio.sleep(wait)
                    try:
                        _video_details_jsonl_log({
                            "event": "retry.server_error",
                            "videoId": video_id,
                            "attempt": attempt,
                            "status": sc,
                            "retryInSec": wait,
                        })
                    except Exception:
                        pass
                    continue

                # Give up for client errors or final attempt
                LOGGER.info("response video_id=%s attempt=%d status=%s body=%s", video_id, attempt, sc, body_preview)
                text = body_preview
                LOGGER.error("RapidAPI error for %s: status=%s body=%s", video_id, sc, text)
                try:
                    _video_details_jsonl_log({
                        "event": "error",
                        "videoId": video_id,
                        "attempt": attempt,
                        "status": sc,
                        "body": text,
                    })
                except Exception:
                    pass
                return self._result(video_id, False, status_code=sc, data=None, error=f"HTTP {sc}: {text}")

            except (httpx.TimeoutException, httpx.RequestError) as e:
                last_exc = e
                # Log response-style entry for errors without HTTP response
                LOGGER.info("response video_id=%s attempt=%d status=%s body=%s", video_id, attempt, "request_error", _log_body(str(e)))
                if attempt < self.max_retries:
                    wait = self.backoff_factor * (2 ** (attempt - 1))
                    LOGGER.warning(
                        "RapidAPI request error for %s: %s. Retrying in %.2fs (attempt %d/%d)",
                        video_id,
                        str(e),
                        wait,
                        attempt,
                        self.max_retries,
                    )
                    try:
                        _video_details_jsonl_log({
                            "event": "retry.request_error",
                            "videoId": video_id,
                            "attempt": attempt,
                            "error": str(e),
                            "retryInSec": wait,
                        })
                    except Exception:
                        pass
                    await asyncio.sleep(wait)
                    continue
                break
            except Exception as e:  # unexpected
                last_exc = e
                LOGGER.exception("Unexpected RapidAPI exception for %s: %s", video_id, str(e))
                # Also log as response for symmetry
                LOGGER.info("response video_id=%s attempt=%d status=%s body=%s", video_id, attempt, "exception", _log_body(str(e)))
                try:
                    _video_details_jsonl_log({
                        "event": "exception",
                        "videoId": video_id,
                        "attempt": attempt,
                        "error": str(e),
                    })
                except Exception:
                    pass
                break

        # All retries exhausted or fatal error
        err = f"Request failed: {str(last_exc) if last_exc else 'unknown error'}"
        LOGGER.info("response video_id=%s attempt=%d status=%s body=%s", video_id, attempt, "failed", err)
        try:
            _video_details_jsonl_log({
                "event": "failed",
                "videoId": video_id,
                "attempt": attempt,
                "error": err,
            })
        except Exception:
            pass
        return self._result(video_id, False, status_code=None, data=None, error=err)

    async def fetch_videos_details(self, video_ids: Sequence[str]) -> List[Dict[str, Any]]:
        """
        Async batch fetch. Preserves input order in results.
        """
        results: List[Optional[Dict[str, Any]]] = [None] * len(video_ids)
        sem = asyncio.Semaphore(max(1, self.concurrency))

        async def worker(idx: int, vid: str, client: httpx.AsyncClient) -> None:
            async with sem:
                results[idx] = await self._fetch_one_async(client, vid)

        timeout = httpx.Timeout(self.timeout_sec)
        async with httpx.AsyncClient(timeout=timeout) as client:
            tasks = [asyncio.create_task(worker(i, v, client)) for i, v in enumerate(video_ids)]
            await asyncio.gather(*tasks)

        # type narrowing
        return [r if r is not None else self._result(video_ids[i], False, error="no result") for i, r in enumerate(results)]

    async def fetch_video_detail(self, video_id: str) -> Dict[str, Any]:
        """
        Async single fetch convenience helper.
        """
        timeout = httpx.Timeout(self.timeout_sec)
        async with httpx.AsyncClient(timeout=timeout) as client:
            return await self._fetch_one_async(client, video_id)

    # ---------- Sync implementation ----------

    def _fetch_one_sync(self, client: httpx.Client, video_id: str) -> Dict[str, Any]:
        if not self.api_key:
            msg = "Missing RapidAPI key"
            LOGGER.error("%s for video_id=%s", msg, video_id)
            LOGGER.info("response video_id=%s attempt=%d status=%s body=%s", video_id, 1, 401, msg)
            try:
                _video_details_jsonl_log({
                    "event": "no_api_key",
                    "videoId": video_id,
                    "attempt": 1,
                    "status": 401,
                    "message": msg,
                })
            except Exception:
                pass
            return self._result(video_id, False, status_code=401, data=None, error=msg)

        last_exc: Optional[Exception] = None
        for attempt in range(1, max(1, self.max_retries) + 1):
            try:
                # Log request (without API key)
                LOGGER.info(
                    "request video_id=%s attempt=%d url=%s params=%s host=%s",
                    video_id,
                    attempt,
                    self.url,
                    self._params(video_id),
                    self.host,
                )
                try:
                    _video_details_jsonl_log({
                        "event": "request",
                        "videoId": video_id,
                        "attempt": attempt,
                        "url": self.url,
                        "params": self._params(video_id),
                        "host": self.host,
                    })
                except Exception:
                    pass

                resp = client.get(self.url, headers=self._headers(), params=self._params(video_id))
                sc = resp.status_code
                body_preview = _log_body(resp.text) if getattr(resp, "text", None) else ""

                if sc == 200:
                    data = resp.json()
                    if isinstance(data, dict) and "videoId" not in data:
                        data["videoId"] = video_id
                    LOGGER.info("response video_id=%s attempt=%d status=%s body=%s", video_id, attempt, sc, body_preview)
                    try:
                        _video_details_jsonl_log({
                            "event": "response",
                            "videoId": video_id,
                            "attempt": attempt,
                            "status": sc,
                            "bodyPreview": body_preview,
                        })
                    except Exception:
                        pass
                    return self._result(video_id, True, status_code=sc, data=data, error=None)

                if sc == 429 and attempt < self.max_retries:
                    LOGGER.info("response video_id=%s attempt=%d status=%s body=%s", video_id, attempt, sc, body_preview)
                    ra = resp.headers.get("Retry-After")
                    wait = None
                    if ra:
                        try:
                            wait = float(ra)
                        except Exception:
                            wait = None
                    if wait is None:
                        wait = self.backoff_factor * (2 ** (attempt - 1))
                    LOGGER.warning(
                        "429 from RapidAPI for %s. Retrying in %.2fs (attempt %d/%d)",
                        video_id,
                        wait,
                        attempt,
                        self.max_retries,
                    )
                    time.sleep(wait)
                    try:
                        _video_details_jsonl_log({
                            "event": "throttle",
                            "videoId": video_id,
                            "attempt": attempt,
                            "status": sc,
                            "retryInSec": wait,
                        })
                    except Exception:
                        pass
                    continue

                if sc >= 500 and attempt < self.max_retries:
                    LOGGER.info("response video_id=%s attempt=%d status=%s body=%s", video_id, attempt, sc, body_preview)
                    wait = self.backoff_factor * (2 ** (attempt - 1))
                    LOGGER.warning(
                        "Server error %s from RapidAPI for %s. Retrying in %.2fs (attempt %d/%d)",
                        sc,
                        video_id,
                        wait,
                        attempt,
                        self.max_retries,
                    )
                    time.sleep(wait)
                    try:
                        _video_details_jsonl_log({
                            "event": "retry.server_error",
                            "videoId": video_id,
                            "attempt": attempt,
                            "status": sc,
                            "retryInSec": wait,
                        })
                    except Exception:
                        pass
                    continue

                LOGGER.info("response video_id=%s attempt=%d status=%s body=%s", video_id, attempt, sc, body_preview)
                text = body_preview
                LOGGER.error("RapidAPI error for %s: status=%s body=%s", video_id, sc, text)
                try:
                    _video_details_jsonl_log({
                        "event": "error",
                        "videoId": video_id,
                        "attempt": attempt,
                        "status": sc,
                        "body": text,
                    })
                except Exception:
                    pass
                return self._result(video_id, False, status_code=sc, data=None, error=f"HTTP {sc}: {text}")

            except (httpx.TimeoutException, httpx.RequestError) as e:
                last_exc = e
                LOGGER.info("response video_id=%s attempt=%d status=%s body=%s", video_id, attempt, "request_error", _log_body(str(e)))
                if attempt < self.max_retries:
                    wait = self.backoff_factor * (2 ** (attempt - 1))
                    LOGGER.warning(
                        "RapidAPI request error for %s: %s. Retrying in %.2fs (attempt %d/%d)",
                        video_id,
                        str(e),
                        wait,
                        attempt,
                        self.max_retries,
                    )
                    try:
                        _video_details_jsonl_log({
                            "event": "retry.request_error",
                            "videoId": video_id,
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
                LOGGER.exception("Unexpected RapidAPI exception for %s: %s", video_id, str(e))
                LOGGER.info("response video_id=%s attempt=%d status=%s body=%s", video_id, attempt, "exception", _log_body(str(e)))
                try:
                    _video_details_jsonl_log({
                        "event": "exception",
                        "videoId": video_id,
                        "attempt": attempt,
                        "error": str(e),
                    })
                except Exception:
                    pass
                break

        err = f"Request failed: {str(last_exc) if last_exc else 'unknown error'}"
        LOGGER.info("response video_id=%s attempt=%d status=%s body=%s", video_id, attempt, "failed", err)
        try:
            _video_details_jsonl_log({
                "event": "failed",
                "videoId": video_id,
                "attempt": attempt,
                "error": err,
            })
        except Exception:
            pass
        return self._result(video_id, False, status_code=None, data=None, error=err)

    def fetch_videos_details_sync(self, video_ids: Sequence[str]) -> List[Dict[str, Any]]:
        """
        Sync batch fetch (sequential). Preserves input order in results.
        Prefer async version for better throughput.
        """
        timeout = httpx.Timeout(self.timeout_sec)
        results: List[Dict[str, Any]] = []
        with httpx.Client(timeout=timeout) as client:
            for vid in video_ids:
                results.append(self._fetch_one_sync(client, vid))
        return results


# ---------- Top-level convenience helpers (independent usage) ----------

async def get_videos_details(
    video_ids: Sequence[str],
    *,
    api_key: Optional[str] = None,
    host: Optional[str] = None,
    url: Optional[str] = None,
    cgeo: Optional[str] = None,
    max_retries: Optional[int] = None,
    backoff_factor: Optional[float] = None,
    concurrency: Optional[int] = None,
    timeout_sec: Optional[float] = None,
) -> List[Dict[str, Any]]:  # get_videos_details()
    """
    Async helper to fetch details for multiple videos.
    Usage from other modules:
        results = await get_videos_details(["dQw4w9WgXcQ", "BaW_jenozKc"])
    """
    # NOTE: cgeo is ignored by RapidAPIClient; env RAPID_CGEO is used exclusively.
    client = RapidAPIClient(
        api_key=api_key,
        host=host,
        url=url,
        cgeo=None,
        max_retries=max_retries,
        backoff_factor=backoff_factor,
        concurrency=concurrency,
        timeout_sec=timeout_sec,
    )
    return await client.fetch_videos_details(video_ids)


def get_videos_details_sync(
    video_ids: Sequence[str],
    *,
    api_key: Optional[str] = None,
    host: Optional[str] = None,
    url: Optional[str] = None,
    cgeo: Optional[str] = None,
    max_retries: Optional[int] = None,
    backoff_factor: Optional[float] = None,
    timeout_sec: Optional[float] = None,
) -> List[Dict[str, Any]]:  # get_videos_details_sync()
    """
    Sync helper to fetch details for multiple videos.
    Usage:
        results = get_videos_details_sync(["dQw4w9WgXcQ"])
    """
    # NOTE: cgeo is ignored by RapidAPIClient; env RAPID_CGEO is used exclusively.
    client = RapidAPIClient(
        api_key=api_key,
        host=host,
        url=url,
        cgeo=None,
        max_retries=max_retries,
        backoff_factor=backoff_factor,
        timeout_sec=timeout_sec,
    )
    return client.fetch_videos_details_sync(video_ids)
