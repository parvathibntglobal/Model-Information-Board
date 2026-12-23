import os
import time
import json
from typing import Any, Dict, Optional

import httpx
import logging
from pathlib import Path
from datetime import date, timedelta, datetime, timezone
from src.telemetry import build_client_from_config, IngestionSource, IngestionStatus, RunTracker
from src.services import llm_waiting  # PORT FIX (ours, #795 review)

# Optional DB-backed settings resolver (fallback to env if unavailable)
try:
    from src.settings_provider import get_secret as _get_secret  # type: ignore
except Exception:
    def _get_secret(key: str, default: Optional[str] = None) -> Optional[str]:
        val = os.getenv(key)
        return val.strip() if isinstance(val, str) and val.strip() != "" else default


__all__ = [
    "RapidAPISearchClient",
]


# Logger setup with daily file output to logs/rapid_search/{YYYY-MM-DD}.log
from src.pipeline_logger import DailyFolderHandler

LOGGER = logging.getLogger("yt.rapidapi_search")
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
try:
    LOGGER.setLevel(LOG_LEVEL)
except Exception:
    LOGGER.setLevel("INFO")
LOGGER.propagate = False

if not any(isinstance(h, DailyFolderHandler) for h in LOGGER.handlers):
    try:
        fh = DailyFolderHandler("rapid_search")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s rapidapi.search %(message)s"))
        fh.setLevel(LOG_LEVEL)
        LOGGER.addHandler(fh)
    except Exception:
        pass

# Steps logger for high-level start/end markers of the keyword search job
STEPS_LOGGER = logging.getLogger("yt.keyword_search_steps")
if not any(isinstance(h, DailyFolderHandler) for h in STEPS_LOGGER.handlers):
    try:
        fh_steps = DailyFolderHandler("keyword_search_steps")
        fh_steps.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        fh_steps.setLevel("INFO")
        STEPS_LOGGER.addHandler(fh_steps)
    except Exception:
        pass
    STEPS_LOGGER.setLevel("INFO")
    STEPS_LOGGER.propagate = False

# Dedicated logger for LLM input/response for Rapid keyword job flow
LLM_LOGGER = logging.getLogger("yt.rapid_keyword_llm")
if not any(isinstance(h, DailyFolderHandler) for h in LLM_LOGGER.handlers):
    try:
        fh_llm = DailyFolderHandler("rapid_keyword_llm")
        fh_llm.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        fh_llm.setLevel("INFO")
        LLM_LOGGER.addHandler(fh_llm)
    except Exception:
        pass
    LLM_LOGGER.setLevel("INFO")
    LLM_LOGGER.propagate = False

DEFAULT_HOST = os.getenv("RAPIDAPI_HOST", "yt-api.p.rapidapi.com").strip() or "yt-api.p.rapidapi.com"
DEFAULT_URL = os.getenv("RAPIDAPI_SEARCH_URL", f"https://{DEFAULT_HOST}/search").strip() or f"https://{DEFAULT_HOST}/search"


# ---------------------------
# Rapid Search JSONL logs (daily) + once-per-process S3 uploader
# Pattern: logs/rapid_search/YYYY-MM-DD.jsonl
# Env:
#   - RAPID_SEARCH_LOG_DIR (base dir for local JSONL; default logs/rapid_search)
#   - S3_RAPID_SEARCH_LOGS_PREFIX (S3 prefix; default logs/rapid_search)
#   - DELETE_LOCAL_RAPID_SEARCH_LOGS (truthy to delete yesterday after upload)
#   - AWS_S3_BUCKET (enable), AWS_REGION/AWS_DEFAULT_REGION (optional)
#   - S3_SET_PUBLIC_READ (truthy to set ACL=public-read)
# ---------------------------
_RS_S3_ATTEMPTED = False


def _rapid_search_daily_log_path() -> str:
    day = date.today().isoformat()
    base_dir = (os.getenv("RAPID_SEARCH_LOG_DIR") or "logs/rapid_search").strip() or "logs/rapid_search"
    try:
        Path(base_dir).mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return str(Path(base_dir) / f"{day}.jsonl")


def _maybe_upload_previous_rapid_search_log_to_s3() -> None:
    bucket = os.getenv("AWS_S3_BUCKET")
    if not bucket:
        return
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    prefix = (os.getenv("S3_RAPID_SEARCH_LOGS_PREFIX", "logs/rapid_search") or "logs/rapid_search").strip("/")
    local_dir = os.getenv("RAPID_SEARCH_LOG_DIR", "logs/rapid_search")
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
        if (os.getenv("DELETE_LOCAL_RAPID_SEARCH_LOGS", "false").strip().lower() in {"1", "true", "yes", "on"}):
            try:
                os.remove(local_path)
            except Exception:
                pass
    except Exception:
        try:
            LOGGER.debug("S3 upload for rapid_search daily log failed", exc_info=True)
        except Exception:
            pass


def _rapid_search_jsonl_log(obj: Dict[str, Any]) -> None:
    global _RS_S3_ATTEMPTED
    if not _RS_S3_ATTEMPTED:
        try:
            _maybe_upload_previous_rapid_search_log_to_s3()
        except Exception:
            pass
        _RS_S3_ATTEMPTED = True
    path = _rapid_search_daily_log_path()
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


class RapidAPISearchClient:
    """
    RapidAPI client for YouTube Search via yt-api.p.rapidapi.com /search.

    Features:
    - Works standalone (no heavy project imports).
    - Retry with exponential backoff and 429 handling (Retry-After honored).
    - Safe logging to logs/rapid_search.log (no API key logged).
    - Configurable query param name (RAPIDAPI_SEARCH_PARAM), defaults to 'query' (common) and can be set to 'q'.

    Environment variables (env-sourced only for region selection):
    - RAPID_API_KEY or RAPIDAPI_KEY: API Key
    - RAPIDAPI_HOST: default yt-api.p.rapidapi.com
    - RAPIDAPI_SEARCH_URL: default https://yt-api.p.rapidapi.com/search
    - RAPIDAPI_SEARCH_PARAM: name of the query parameter for the search term; default 'query'
    - RAPID_CGEO: region code, e.g., IN/US/DE (optional)
    - RAPIDAPI_MAX_RETRIES: default 3
    - RAPIDAPI_BACKOFF_FACTOR: default 1.0 (seconds)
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
        timeout_sec: Optional[float] = None,
        query_param_name: Optional[str] = None,
        upload_date: Optional[str] = None,
    ) -> None:
        # LANE RULE (ours, anooj 2026-12-11): YT-API /search's upload_date option
        # (hour, today, week, month, year). None sends nothing, as the team did;
        # only the keyword job passes it (KEYWORDS_UPLOAD_DATE), so channel
        # discovery searches are unchanged.
        self.upload_date = (upload_date or "").strip() or None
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
        self.url = (url or os.getenv("RAPIDAPI_SEARCH_URL") or DEFAULT_URL).strip() or DEFAULT_URL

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
            self.timeout_sec = float(
                timeout_sec if timeout_sec is not None else os.getenv("RAPIDAPI_TIMEOUT_SEC", "30")
            )
        except Exception:
            self.timeout_sec = 30.0

        # Optional region selection to influence geolocation edge
        # NOTE: cgeo is now env-only. Any explicit constructor argument is ignored.
        try:
            if cgeo is not None and str(cgeo).strip() != "":
                LOGGER.warning("RapidAPISearchClient: 'cgeo' argument is ignored; using RAPID_CGEO from environment only")
        except Exception:
            pass
        self.cgeo = (os.getenv("RAPID_CGEO", "")).strip() or None

        # Query parameter name for the search term
        self.query_param_name = (query_param_name or os.getenv("RAPIDAPI_SEARCH_PARAM") or "query").strip() or "query"

    # ---------- Shared helpers ----------

    def _headers(self) -> Dict[str, str]:
        # IMPORTANT: Do not log API key
        return {
            "X-RapidAPI-Key": self.api_key,
            "X-RapidAPI-Host": self.host,
            "Content-Type": "application/json",
        }

    def _params(self, keyword: str, *, continuation: Optional[str] = None) -> Dict[str, str]:
        p = {self.query_param_name: keyword}
        p["type"] = "video"
        p["sort_by"] = "relevance"
        if self.upload_date:
            p["upload_date"] = self.upload_date
        if self.cgeo:
            p["cgeo"] = self.cgeo
        if continuation:
            p["continuation"] = continuation
        return p

    @staticmethod
    def _result(
        ok: bool,
        *,
        status_code: Optional[int] = None,
        data: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
        keyword: Optional[str] = None,
    ) -> Dict[str, Any]:
        return {
            "ok": ok,
            "status_code": status_code,
            "data": data,
            "error": error,
            "keyword": keyword,
        }

    # ---------- Sync implementation ----------

    def search(self, keyword: str, *, continuation: Optional[str] = None) -> Dict[str, Any]:
        """
        Perform a single search request for the given keyword.
        Returns dict: { ok, status_code, data, error, keyword }
        """
        if not self.api_key:
            msg = "Missing RapidAPI key"
            LOGGER.error("%s for keyword=%s", msg, keyword)
            # Log as a response too (to satisfy input/response logging)
            LOGGER.info("response keyword=%s attempt=%d status=%s body=%s", keyword, 1, 401, msg)
            try:
                _rapid_search_jsonl_log({
                    "event": "no_api_key",
                    "keyword": keyword,
                    "attempt": 1,
                    "status": 401,
                    "message": msg,
                })
            except Exception:
                pass
            return self._result(False, status_code=401, data=None, error=msg, keyword=keyword)

        timeout = httpx.Timeout(self.timeout_sec)
        last_exc: Optional[Exception] = None

        with httpx.Client(timeout=timeout) as client:
            for attempt in range(1, max(1, self.max_retries) + 1):
                try:
                    params = self._params(keyword, continuation=continuation)
                    # Log request (no key)
                    LOGGER.info(
                        "request keyword=%s attempt=%d url=%s params=%s host=%s",
                        keyword,
                        attempt,
                        self.url,
                        params,
                        self.host,
                    )
                    try:
                        _rapid_search_jsonl_log({
                            "event": "request",
                            "keyword": keyword,
                            "attempt": attempt,
                            "url": self.url,
                            "params": params,
                            "host": self.host,
                        })
                    except Exception:
                        pass

                    resp = client.get(self.url, headers=self._headers(), params=params)
                    sc = resp.status_code
                    body_preview = _log_body(resp.text) if getattr(resp, "text", None) else ""

                    if sc == 200:
                        data = resp.json()
                        # Log response
                        LOGGER.info("response keyword=%s attempt=%d status=%s body=%s", keyword, attempt, sc, body_preview)
                        try:
                            _rapid_search_jsonl_log({
                                "event": "response",
                                "keyword": keyword,
                                "attempt": attempt,
                                "status": sc,
                                "bodyPreview": body_preview,
                                "continuation": continuation,
                            })
                        except Exception:
                            pass
                        # PORT FIX (defect #41): YT-API answers a refused request (an
                        # invalid filter value) with HTTP 200 and {"error": ...}; that
                        # was returned as ok with no videos, so a run looked empty, not
                        # failed. It is a failure now, and is not retried.
                        if isinstance(data, dict) and data.get("error"):
                            return self._result(False, status_code=sc, data=None,
                                                error=str(data.get("error"))[:300], keyword=keyword)
                        return self._result(True, status_code=sc, data=data, error=None, keyword=keyword)

                    # 429 handling with Retry-After if provided
                    if sc == 429 and attempt < self.max_retries:
                        LOGGER.info("response keyword=%s attempt=%d status=%s body=%s", keyword, attempt, sc, body_preview)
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
                            "429 from RapidAPI search for %s. Retrying in %.2fs (attempt %d/%d)",
                            keyword,
                            wait,
                            attempt,
                            self.max_retries,
                        )
                        try:
                            _rapid_search_jsonl_log({
                                "event": "throttle",
                                "keyword": keyword,
                                "attempt": attempt,
                                "status": sc,
                                "retryInSec": wait,
                            })
                        except Exception:
                            pass
                        time.sleep(wait)
                        continue

                    # Retry for server errors
                    if sc >= 500 and attempt < self.max_retries:
                        LOGGER.info("response keyword=%s attempt=%d status=%s body=%s", keyword, attempt, sc, body_preview)
                        wait = self.backoff_factor * (2 ** (attempt - 1))
                        LOGGER.warning(
                            "Server error %s from RapidAPI search for %s. Retrying in %.2fs (attempt %d/%d)",
                            sc,
                            keyword,
                            wait,
                            attempt,
                            self.max_retries,
                        )
                        try:
                            _rapid_search_jsonl_log({
                                "event": "retry.server_error",
                                "keyword": keyword,
                                "attempt": attempt,
                                "status": sc,
                                "retryInSec": wait,
                            })
                        except Exception:
                            pass
                        time.sleep(wait)
                        continue

                    # Client error or final attempt -> return
                    LOGGER.info("response keyword=%s attempt=%d status=%s body=%s", keyword, attempt, sc, body_preview)
                    text = body_preview
                    LOGGER.error("RapidAPI search error for %s: status=%s body=%s", keyword, sc, text)
                     # JSONL error log
                    try:
                        _rapid_search_jsonl_log({
                            "event": "error",
                            "keyword": keyword,
                            "attempt": attempt,
                            "status": sc,
                            "body": text,
                        })
                    except Exception:
                        pass
                    return self._result(False, status_code=sc, data=None, error=f"HTTP {sc}: {text}", keyword=keyword)

                except (httpx.TimeoutException, httpx.RequestError) as e:
                    last_exc = e
                    LOGGER.info("response keyword=%s attempt=%d status=%s body=%s", keyword, attempt, "request_error", _log_body(str(e)))
                    if attempt < self.max_retries:
                        wait = self.backoff_factor * (2 ** (attempt - 1))
                        LOGGER.warning(
                            "RapidAPI search request error for %s: %s. Retrying in %.2fs (attempt %d/%d)",
                            keyword,
                            str(e),
                            wait,
                            attempt,
                            self.max_retries,
                        )
                        try:
                            _rapid_search_jsonl_log({
                                "event": "retry.request_error",
                                "keyword": keyword,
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
                    LOGGER.exception("Unexpected RapidAPI search exception for %s: %s", keyword, str(e))
                    LOGGER.info("response keyword=%s attempt=%d status=%s body=%s", keyword, attempt, "exception", _log_body(str(e)))
                    try:
                        _rapid_search_jsonl_log({
                            "event": "exception",
                            "keyword": keyword,
                            "attempt": attempt,
                            "error": str(e),
                        })
                    except Exception:
                        pass
                    break

        err = f"Request failed: {str(last_exc) if last_exc else 'unknown error'}"
        LOGGER.info("response keyword=%s attempt=%d status=%s body=%s", keyword, attempt, "failed", err)
        try:
            _rapid_search_jsonl_log({
                "event": "failed",
                "keyword": keyword,
                "attempt": attempt,
                "error": err,
            })
        except Exception:
            pass
        return self._result(False, status_code=None, data=None, error=err, keyword=keyword)


# --------- JOB HELPER: Run KEYWORDS via RapidAPI (used by jobs/run-now {"job":"keywords"}) ---------

def searched_and_failed(per_term: object) -> list[dict[str, object]]:
    """The per-term entries of a keyword run whose search failed (`ok` not True).

    An entry that is not a dict, or has no `ok`, counts as failed: an unreadable
    answer is never read as a search that worked (PORT FIX, 2026-12-23)."""
    if not isinstance(per_term, list):
        return []
    return [
        e if isinstance(e, dict) else {"error": f"unreadable entry: {e!r}"}
        for e in per_term
        if not (isinstance(e, dict) and e.get("ok") is True)
    ]


def keywords_job_result(result: object, started_at: str) -> dict[str, object]:
    """The job dispatcher's answer for a keyword run, from its own result.

    Both dispatchers (src/internal_api.py and src/api/utils.py `_run_job`)
    called run_keywords_via_rapidapi and threw its result away, so a run whose
    every search failed still answered SUCCESS (PORT FIX, 2026-12-23). No
    result, or one that is not a dict, is a failure, never a success."""
    if not isinstance(result, dict) or result.get("ok") is not True:
        err = result.get("error") if isinstance(result, dict) else f"no result: {result!r}"
        return {"ok": False, "source": "KEYWORDS", "status": "FAILED", "error": err,
                "startedAt": started_at}
    summary = result.get("summary") if isinstance(result.get("summary"), dict) else {}
    failed = int(summary.get("failed_terms") or 0)
    per_term = summary.get("keywords") if isinstance(summary.get("keywords"), list) else []
    return {
        "ok": True,
        "source": "KEYWORDS",
        "status": "PARTIAL" if failed else "SUCCESS",
        "startedAt": started_at,
        "searched": len(per_term),
        "failed_terms": failed,
        "inserted": summary.get("inserted"),
        "selected": summary.get("selected"),
    }


def run_keywords_via_rapidapi(max_per_keyword: int | None = None) -> dict[str, object]:
    """
    Execute the KEYWORDS ingestion using RapidAPI /search instead of Playwright scraping.

    Steps:
    - Load 'primary' keywords from DB (relevance_keywords)
    - For each keyword: fetch results from RapidAPI, normalize items
    - Upsert channels/videos (feed_type='KEYWORD') via storage
    - Run LLM selector to set SELECTED/SKIPPED statuses across all fetched items

    Returns: { ok: bool, summary: { keywords: [...], inserted: int, selected: int, updated: int } }
    Raises RuntimeError on missing configuration (e.g., no POSTGRES_URL or no keywords).
    """
    log = logging.getLogger("yt.rapidapi_search.job")

    # Resolve limits
    try:
        max_kw = (max_per_keyword if max_per_keyword is not None else int(os.getenv("KEYWORDS_MAX_PER", "50")))
    except Exception:
        max_kw = 50
    if max_kw <= 0:
        max_kw = 50

    # Resolve DB + keywords
    dsn = os.getenv("POSTGRES_URL")
    if not dsn:
        raise RuntimeError("POSTGRES_URL is not configured")

    # Lazy imports to avoid heavy dependencies at module import time and avoid cycles
    try:
        from src.api.utils import get_bg_db_connection as get_db_connection  # [src/api/utils.py](src/api/utils.py)
    except Exception as e:
        raise RuntimeError(f"Database utils unavailable: {e}") from e

    try:
        conn = get_db_connection()
    except Exception as e:
        raise RuntimeError(f"Database unavailable: {e}") from e

    keywords: list[str] = []
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT keyword FROM relevance_keywords WHERE priority_type = %s ORDER BY keyword ASC",
                ("primary",),
            )
            rows = cur.fetchall() or []
        for r in rows:
            try:
                kw = (r.get("keyword") if isinstance(r, dict) else r[0])
                s = str(kw).strip()
                if s:
                    keywords.append(s)
            except Exception:
                continue
    finally:
        try:
            conn.close()
        except Exception:
            pass

    if not keywords:
        raise RuntimeError(
            "No primary keywords available from database or database unavailable. "
            "Seed keywords via /api/v1/admin/relevance-keywords with priorityType=primary."
        )

    # Storage and LLM selector
    # Telemetry: record run to ingestion_runs (KEYWORDS)
    client = build_client_from_config(Path("config/config.yml"))
    tracker = RunTracker(client=client, source=IngestionSource.KEYWORDS)
    status = IngestionStatus.SUCCESS

    try:
        from src.storage import PostgresStorage  # [src/storage.py](src/storage.py)
    except Exception as e:
        raise RuntimeError(f"Storage module unavailable: {e}") from e

    try:
        from src.agents.home_recommendation_selection_agent import call_llm as _home_call_llm  # [home_recommendation_selection_agent.call_llm()](src/agents/home_recommendation_selection_agent.py:461)
    except Exception:
        _home_call_llm = None  # type: ignore

    # LANE RULE (ours, anooj 2026-12-11): ask the search for recent uploads only.
    # Tried on 3 keywords (README, Phase 2 lane rule 4): upload_date=month gave
    # 20 of 20 results under 60 days; the team's relevance-only search gave 15
    # of 40. Setting KEYWORDS_UPLOAD_DATE (settings table, then env); "none"
    # sends no date option, as the team did. fresh_search_items still applies.
    try:
        from src.settings_provider import get_setting_value as _gsv
        _ud = (_gsv("KEYWORDS_UPLOAD_DATE") or os.getenv("KEYWORDS_UPLOAD_DATE") or "month").strip().lower()
    except Exception:
        _ud = (os.getenv("KEYWORDS_UPLOAD_DATE") or "month").strip().lower()
    client = RapidAPISearchClient(upload_date=None if _ud == "none" else _ud)
    storage = PostgresStorage(dsn)

    summary: dict[str, object] = {"keywords": [], "inserted": 0, "selected": 0, "updated": 0}
    all_llm_items: list[dict[str, object]] = []
    all_channel_ids: set[str] = set()

    def _load_keyword_prompt() -> str:
        """
        Load the keyword selection prompt from env or default to prompts/home_selection_prompt.txt.
        Env: KEYWORD_PROMPT_FILE (path relative to project root or absolute).
        """
        try:
            override = os.getenv("KEYWORD_PROMPT_FILE")
            path: str
            if override:
                path = override if os.path.isabs(override) else os.path.abspath(override)
            else:
                here = os.path.dirname(__file__)
                # Fix: Go up two levels from src/services/ to reach project root
                path = os.path.abspath(os.path.join(here, "..", "..", "prompts", "home_selection_prompt.txt"))
            with open(path, "r", encoding="utf-8") as fh:
                return fh.read()
        except Exception as e:
            # Log when fallback is used so the issue is visible
            try:
                LOGGER.error("Failed to load keyword prompt from %s: %s. Using minimal fallback prompt.", path if 'path' in locals() else 'unknown', str(e))
            except Exception:
                pass
            return "You are an AI selection agent. Return a JSON object with {\"decisions\": [...]}."

    try:
        STEPS_LOGGER.info("job.keywords.start terms=%d maxPerKeyword=%d", len(keywords), max_kw)
    except Exception:
        pass

    def _coerce_str(v: object) -> str | None:
        try:
            s = (v if isinstance(v, str) else str(v)).strip()
            return s if s else None
        except Exception:
            return None

    def _first_thumb_url(thumbnails: object) -> str | None:
        if isinstance(thumbnails, list):
            for t in thumbnails:
                try:
                    u = t.get("url") if isinstance(t, dict) else None
                    if isinstance(u, str) and u.strip():
                        return u.strip()
                except Exception:
                    continue
        return None

    def _parse_duration_text(value: str | None) -> int | None:
        if not value:
            return None
        token = value.strip()
        if not token:
            return None
        try:
            parts = [int(p) for p in token.split(":")]
        except Exception:
            return None
        seconds = 0
        mult = 1
        for p in reversed(parts):
            seconds += p * mult
            mult *= 60
        return seconds

    def _extract_search_videos(payload: dict[str, object]) -> list[dict[str, object]]:
        out: list[dict[str, object]] = []
        data = payload.get("data")
        if not isinstance(data, list):
            return out
        for it in data:
            if not isinstance(it, dict):
                continue
            if (it.get("type") or "").lower() != "video":
                continue
            vid = _coerce_str(it.get("videoId"))
            title = _coerce_str(it.get("title"))
            if not vid or not title:
                continue
            out.append(
                {
                    "videoId": vid,
                    "title": title,
                    "description": _coerce_str(it.get("description")),
                    "channelId": _coerce_str(it.get("channelId")),
                    "channelTitle": _coerce_str(it.get("channelTitle")),
                    "lengthText": _coerce_str(it.get("lengthText")),
                    "viewCount": _coerce_str(it.get("viewCount")),
                    "thumbnail": it.get("thumbnail") if isinstance(it.get("thumbnail"), list) else [],
                    # PORT FIX: the job below reads v.get("publishedTimeText") to set
                    # published_at, but this list never carried it, so every keyword
                    # video was stored with published_at NULL. YT-API /search sends it.
                    "publishedTimeText": it.get("publishedTimeText") if isinstance(it.get("publishedTimeText"), str) else None,
                }
            )
        return out

    try:
        for term in keywords:
            try:
                STEPS_LOGGER.info("job.keywords.term.start term=%s", term)
            except Exception:
                pass
            res = client.search(term)
            ok = bool(res.get("ok"))
            data = res.get("data") if isinstance(res, dict) else None
            if not ok or not isinstance(data, dict):
                err = res.get("error") if isinstance(res, dict) else "unknown"
                try:
                    log.error("RapidAPI search failed for term=%s error=%s", term, err)
                except Exception:
                    pass
                kw_list = summary.get("keywords")
                if isinstance(kw_list, list):
                    kw_list.append({"term": term, "ok": False, "error": err})
                else:
                    summary["keywords"] = [{"term": term, "ok": False, "error": err}]
                continue

            vids = _extract_search_videos(data)[:max_kw]
            try:
                tracker.inc("found", len(vids))
            except Exception:
                pass
            # LANE RULE (ours, anooj 2026-12-11): keyword search returns videos of
            # any age (17 of 20 dated keyword videos were over 60 days old). A
            # result uploaded more than VIDEO_RETENTION_DAYS ago is dropped here,
            # before it is stored or sent to the selector. No readable time: kept.
            from src.agents.lane_rules import fresh_search_items
            from src.storage import PostgresStorage as _PS
            vids, _too_old, _undated = fresh_search_items(vids, _PS._parse_relative_time)
            try:
                tracker.inc("too_old", _too_old)
                tracker.inc("undated_kept", _undated)
                STEPS_LOGGER.info("job.keywords.term.age term=%s too_old=%d undated_kept=%d kept=%d",
                                  term, _too_old, _undated, len(vids))
            except Exception:
                pass

            # Pre-fetch existing IDs
            ids = [v.get("videoId") for v in vids if isinstance(v, dict) and v.get("videoId")]
            try:
                existing_ids = storage.get_existing_video_ids(ids) if ids else []
            except Exception:
                existing_ids = []
            existing_set = set(existing_ids or [])
            try:
                tracker.inc("existing", len(existing_set))
            except Exception:
                pass
            # Diagnostics: existing vs new per keyword
            try:
                existing_cnt = len(existing_set)
                new_cnt = max(0, len(ids) - existing_cnt)
                STEPS_LOGGER.info("job.keywords.term.stats term=%s existing=%d new=%d", term, existing_cnt, new_cnt)
            except Exception:
                pass

            per_kw_llm: list[dict[str, object]] = []
            to_upsert: list[dict[str, object]] = []

            for v in vids:
                if not isinstance(v, dict):
                    continue
                vid = str(v.get("videoId"))
                title = str(v.get("title"))
                desc = _coerce_str(v.get("description"))
                ch_id = _coerce_str(v.get("channelId"))
                ch_title = _coerce_str(v.get("channelTitle"))
                length_text = _coerce_str(v.get("lengthText"))
                thumb = _first_thumb_url(v.get("thumbnail"))

                # Ensure minimal channel row exists for FK
                resolved_channel_id = ch_id or (f"@{(ch_title or 'unknown').lower().replace(' ', '_')}") if ch_title else f"unknown_{vid}"
                try:
                    storage.upsert_channel(
                        yt_channel_id=resolved_channel_id,
                        name=ch_title,
                        canonical_url=(f"https://www.youtube.com/channel/{ch_id}" if ch_id else None),
                        handle=(None if not ch_title else f"@{ch_title.lower().replace(' ', '')}"),
                        subscriber_text=None,
                        is_subscribed=None,
                        thumbnail_url=thumb,
                        description=None,
                    )
                except Exception:
                    pass
                # Track channels discovered; skip synthetic unknown_* placeholders
                try:
                    if resolved_channel_id and not str(resolved_channel_id).startswith("unknown_"):
                        all_channel_ids.add(resolved_channel_id)
                except Exception:
                    pass

                if vid not in existing_set:
                    # Extract publishedTimeText for published_at parsing
                    # PORT FIX: _coerce_str(None) returns the text "None", which was
                    # stored in raw_payload; an absent value now stays None.
                    published_time_text = _coerce_str(v.get("publishedTimeText")) if v.get("publishedTimeText") else None
                    raw_payload: dict[str, object] = {
                        "rapidapi": v,
                        "viewCountText": v.get("viewCount"),
                        "publishedTimeText": published_time_text,
                        "metadata": {
                            "description": desc,
                            "thumbnail_url": thumb,
                        },
                    }
                    # Parse published_at from publishedTimeText if available
                    published_at_dt = None
                    try:
                        from src.storage import PostgresStorage  # [PostgresStorage](src/storage.py:24)
                        if published_time_text:
                            published_at_dt = PostgresStorage._parse_relative_time(published_time_text)
                    except Exception:
                        published_at_dt = None
                    
                    to_upsert.append(
                        {
                            "yt_video_id": vid,
                            "yt_channel_id": resolved_channel_id,
                            "title": title,
                            "watch_url": f"https://www.youtube.com/watch?v={vid}",
                            "description": desc,
                            "duration_text": length_text,
                            "raw_payload": raw_payload,
                            "feed_type": "KEYWORD",
                            "published_at": published_at_dt,
                        }
                    )

                per_kw_llm.append(
                    {
                        "videoId": vid,
                        "title": title,
                        "description": desc or "",
                        "durationSec": _parse_duration_text(length_text),
                        "watchUrl": f"https://www.youtube.com/watch?v={vid}",
                    }
                )

            inserted = 0
            if to_upsert:
                try:
                    storage.upsert_videos(to_upsert)
                    inserted = len(to_upsert)
                except Exception as e:
                    try:
                        log.exception("Video upsert failed for term=%s: %s", term, str(e))
                    except Exception:
                        pass
                    inserted = 0

            # Accumulate summary + LLM items
            try:
                tracker.inc("new", inserted)
            except Exception:
                pass
            kw_list2 = summary.get("keywords")
            if isinstance(kw_list2, list):
                kw_list2.append({"term": term, "ok": True, "count": len(vids), "inserted": inserted})
            summary["inserted"] = int(summary.get("inserted", 0)) + inserted  # type: ignore[arg-type]
            all_llm_items.extend(per_kw_llm)
            try:
                STEPS_LOGGER.info("job.keywords.term.end term=%s count=%d inserted=%d", term, len(vids), inserted)
            except Exception:
                pass

        # PORT FIX (ours, anooj 2026-12-23): a search that failed was logged and
        # skipped, and the run still finished SUCCESS. On 2026-12-23 at 09:36 IST
        # the machine had no internet, every search failed, 0 videos were
        # collected, and the run said SUCCESS. Every search failed -> the run
        # fails (raised here, so the handler below records FAILED and returns
        # ok False); some failed -> PARTIAL. A search that answered with no new
        # video is not a failure: nothing new can be the right answer.
        failed_terms = searched_and_failed(summary.get("keywords"))
        summary["failed_terms"] = len(failed_terms)
        if failed_terms and len(failed_terms) == len(keywords):
            raise RuntimeError(
                f"every keyword search failed ({len(failed_terms)} of {len(keywords)}); "
                f"first error: {failed_terms[0].get('error')}"
            )
        if failed_terms and status == IngestionStatus.SUCCESS:
            status = IngestionStatus.PARTIAL
            try:
                tracker.set_error(
                    f"{len(failed_terms)} of {len(keywords)} keyword searches failed; "
                    f"first error: {failed_terms[0].get('error')}"
                )
            except Exception:
                pass

        # Enrich channel descriptions for NEW channels discovered via keyword search that lack description
        if all_channel_ids:
            try:
                STEPS_LOGGER.info("job.keywords.channels.enrich.start count=%d", len(all_channel_ids))
            except Exception:
                pass
            try:
                missing_ids: list[str] = []
                try:
                    conn_ch = storage._ensure_conn()  # type: ignore[attr-defined]
                    with conn_ch.cursor() as cur_ch:
                        # Fetch channels with empty description regardless of whether videos are NEW or not
                        # This ensures we enrich channel metadata even for channels discovered via keywords
                        cur_ch.execute(
                            "SELECT yt_channel_id FROM channels WHERE yt_channel_id = ANY(%s) AND COALESCE(description,'') = ''",
                            (list(all_channel_ids),),
                        )
                        rows = cur_ch.fetchall() or []
                        missing_ids = [r[0] for r in rows if r and r[0]]
                except Exception:
                    missing_ids = []
                updated_cnt = 0
                if missing_ids:
                    try:
                        from src.services.rapidapi_channel_client import get_channel_details_sync  # [get_channel_details_sync](src/services/rapidapi_channel_client.py:383)
                    except Exception:
                        get_channel_details_sync = None  # type: ignore
                    for cid in missing_ids:
                        try:
                            if not get_channel_details_sync:
                                break
                            res = get_channel_details_sync(cid)
                            if not isinstance(res, dict) or not res.get("ok"):
                                continue
                            data = res.get("data") or {}
                            meta = data.get("meta") if isinstance(data, dict) else None
                            src = meta if isinstance(meta, dict) else data
                            name = (src.get("title") or src.get("name") or src.get("channelTitle") or "").strip() or None
                            handle = (src.get("handle") or src.get("channelHandle") or "").strip() or None
                            desc = (src.get("description") or "").strip() or None
                            channel_url = (src.get("canonicalUrl") or src.get("channelUrl") or "").strip() or None
                            if not channel_url:
                                channel_url = f"https://www.youtube.com/channel/{cid}"
                            storage.upsert_channel(
                                yt_channel_id=cid,
                                name=name,
                                canonical_url=channel_url,
                                handle=handle,
                                subscriber_text=None,
                                is_subscribed=None,
                                thumbnail_url=None,
                                description=desc,
                            )
                            updated_cnt += 1
                        except Exception:
                            continue
                try:
                    STEPS_LOGGER.info("job.keywords.channels.enrich.end requested=%d updated=%d", len(missing_ids), updated_cnt)
                except Exception:
                    pass
            except Exception:
                pass

        # PORT FIX (ours, #795 review): videos an unanswered call left waiting
        # rejoin this run (a search that does not find them again would never
        # send them), rebuilt from their stored row.
        try:
            _have = {str(it.get("videoId") or it.get("yt_video_id")) for it in all_llm_items}
            for _w in llm_waiting.still_new(storage._ensure_conn(), "keywords", exclude=_have):
                all_llm_items.append({
                    "videoId": _w["yt_video_id"],
                    "title": _w.get("title") or "",
                    "description": _w.get("description") or "",
                    "durationSec": _w.get("duration_sec"),
                    "watchUrl": _w.get("watch_url") or f"https://www.youtube.com/watch?v={_w['yt_video_id']}",
                })
        except Exception as e:
            log.warning("waiting videos not read (they stay listed): %s", e)

        # LLM selection over NEW videos only (filter out videos that already have a status)
        # Query DB to find which videos from all_llm_items are still in NEW status
        llm_candidate_ids = [str(it.get("videoId") or it.get("yt_video_id")) for it in all_llm_items if it.get("videoId") or it.get("yt_video_id")]
        new_status_video_ids: set[str] = set()
        if llm_candidate_ids:
            try:
                conn_status = storage._ensure_conn()  # type: ignore[attr-defined]
                with conn_status.cursor() as cur_status:
                    cur_status.execute(
                        "SELECT yt_video_id FROM videos WHERE yt_video_id = ANY(%s) AND status = 'NEW'",
                        (llm_candidate_ids,),
                    )
                    status_rows = cur_status.fetchall() or []
                    new_status_video_ids = {r[0] for r in status_rows if r and r[0]}
            except Exception:
                # Fallback: if query fails, process all to be safe
                new_status_video_ids = set(llm_candidate_ids)
        
        # Filter all_llm_items to only include videos with NEW status
        llm_items_filtered = [it for it in all_llm_items if (it.get("videoId") or it.get("yt_video_id")) in new_status_video_ids]
        
        keywords_waiting: Dict[str, str] = {}  # PORT FIX (ours, #795 review)
        if _home_call_llm and llm_items_filtered:
            try:
                prompt = _load_keyword_prompt()
                try:
                    STEPS_LOGGER.info("job.keywords.llm.start count=%d (filtered_from=%d)", len(llm_items_filtered), len(all_llm_items))
                except Exception:
                    pass
                # Job LLM I/O logging to logs/rapid_keyword_llm.log
                try:
                    LLM_LOGGER.info(
                        "llm.request items=%d sample_ids=%s",
                        len(llm_items_filtered),
                        [(i.get("videoId") or i.get("yt_video_id")) for i in llm_items_filtered[:10]],
                    )
                except Exception:
                    pass
                
                # Process in smaller chunks to ensure model follows schema (max 15 items per chunk)
                CHUNK_SIZE = 15

                def _chunk_logged(n, chunk, got):
                    try:
                        LLM_LOGGER.info("llm.chunk idx=%d size=%d decisions=%d", n, len(chunk), len(got))
                    except Exception:
                        pass

                def _chunk_failed(n, e):
                    try:
                        LLM_LOGGER.error("llm.chunk.error idx=%d error=%s", n, str(e))
                    except Exception:
                        pass

                # PORT FIX (ours, #795 review): the team's chunk loop, in
                # llm_waiting.ask_in_chunks; unanswered chunks wait.
                decisions, keywords_waiting = llm_waiting.ask_in_chunks(
                    lambda chunk: _home_call_llm(prompt, chunk), llm_items_filtered, CHUNK_SIZE,
                    on_chunk=_chunk_logged, on_error=_chunk_failed,
                )

                try:
                    LLM_LOGGER.info("llm.decisions total=%d", len(decisions))
                except Exception:
                    pass
            except Exception as e:
                decisions = []
                try:
                    log.exception("LLM selection failed: %s", str(e))
                except Exception:
                    pass
                try:
                    LLM_LOGGER.error("llm.error %s", str(e))
                except Exception:
                    pass
                # Mark run as partial failure for telemetry
                try:
                    tracker.set_error(str(e))
                except Exception:
                    pass
                status = IngestionStatus.PARTIAL

            # Normalize extended updates: (videoId, status, skip_reason, select_reason, relevance_score, relevance_rationale)
            updates_ext: list[tuple] = []
            for dec in decisions:
                if not isinstance(dec, dict):
                    continue
                vid = _coerce_str(dec.get("videoId") or dec.get("video_id"))
                if not vid:
                    continue
                status_token = (str(dec.get("status") or "")).strip().upper()
                if status_token not in {"SELECTED", "SKIPPED"}:
                    continue
                skip_reason = _coerce_str(dec.get("skip_reason") or dec.get("skipReason"))
                select_reason = _coerce_str(dec.get("select_reason") or dec.get("selectReason") or dec.get("reason"))
                score_raw = dec.get("relevanceScore") or dec.get("relevance_score") or dec.get("score")
                try:
                    score_val = float(score_raw) if score_raw is not None else None
                except Exception:
                    score_val = None
                rationale = _coerce_str(dec.get("rationale"))
                if status_token == "SELECTED":
                    skip_reason = None
                else:
                    select_reason = None
                updates_ext.append((vid, status_token, skip_reason, select_reason, score_val, rationale))

            # PORT FIX (ours, #795 review): the unanswered wait for the next run.
            if keywords_waiting:
                llm_waiting.add("keywords", list(keywords_waiting), next(iter(keywords_waiting.values())))

            if updates_ext:
                try:
                    storage.update_video_selection_with_score(updates_ext)
                    llm_waiting.done("keywords", [u[0] for u in updates_ext])  # PORT FIX (ours, #795)
                    summary["updated"] = len(updates_ext)
                    summary["selected"] = sum(1 for it in updates_ext if len(it) >= 2 and it[1] == "SELECTED")
                    try:
                        STEPS_LOGGER.info("job.keywords.llm.end updated=%d selected=%d", summary["updated"], summary["selected"])
                    except Exception:
                        pass
                    # Telemetry counters for updates and selections
                    try:
                        tracker.inc("updated", int(summary["updated"]))
                        tracker.inc("selected", int(summary["selected"]))
                    except Exception:
                        pass
                except Exception as e:
                    try:
                        log.exception("Status updates failed: %s", str(e))
                    except Exception:
                        pass

        try:
            STEPS_LOGGER.info("job.keywords.end inserted=%s updated=%s selected=%s", summary.get("inserted"), summary.get("updated"), summary.get("selected"))
        except Exception:
            pass
        # Finish telemetry run (persist to ingestion_runs)
        try:
            tracker.finish(status)
        except Exception:
            pass
        return {"ok": True, "summary": summary}
    except Exception as e:
        # Ensure the telemetry run is finalized on failure as well
        try:
            try:
                tracker.set_error(str(e))
            except Exception:
                pass
            status = IngestionStatus.FAILED
            try:
                tracker.finish(status)
            except Exception:
                pass
        except Exception:
            # Never let telemetry handling crash the job wrapper path
            pass
        return {"ok": False, "summary": summary, "error": str(e)}
    finally:
        try:
            storage.close()
        except Exception:
            pass
