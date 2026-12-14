import os
import json
import re
import random
import time
from collections import defaultdict
import psycopg
from psycopg.rows import dict_row
import requests
import logging
from pathlib import Path
from dotenv import load_dotenv
from datetime import date, datetime, timezone, timedelta
from typing import Dict, Any
from src.settings_provider import get_setting_value, get_secret
from src.db_pool import get_bg_connection
from src.transcript_processor import TranscriptProcessor
from src.pipeline_logger import script_logger, log_step
from src.agents.tools.agent_io_logger import log_agent_io

try:
    from src.llm_usage_tracker import track_llm_usage, extract_usage
except Exception:
    track_llm_usage = lambda **kwargs: None
    extract_usage = lambda resp_json: {}

# Load environment variables from project .env file
load_dotenv()

"""
# Environment Configuration:
#  - OPENROUTER_API_KEY: API key for OpenRouter (used for Authorization header)
#  - OPENROUTER_API_URL: API endpoint URL (defaults to https://openrouter.ai/api/v1/chat/completions)
#  - OPENROUTER_MODEL: Model name (defaults to gemini-flash-1.5)
Agent to select videos after ingestion using OpenRouter 'gemini-flash-1.5' model.
Reads selection criteria from prompts/selection_prompt.txt and applies decisions via DB updates.
"""

OPENROUTER_API_URL = get_setting_value("OPENROUTER_API_URL") or os.getenv("OPENROUTER_API_URL", "https://openrouter.ai/api/v1/chat/completions")
# Normalize model: prefer DB setting; treat legacy 'gemini-flash-1.5' as invalid in downstream logic if needed
_env_model = (get_setting_value("OPENROUTER_MODEL") or os.getenv("OPENROUTER_MODEL", "")).strip()
# MODEL_NAME = _env_model if _env_model and _env_model.lower() != "gemini-flash-1.5" else "gemini-flash-1.5"
# OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")

MODEL_NAME = get_setting_value("OPENROUTER_MODEL") or os.getenv("OPENROUTER_MODEL", "google/gemini-2.5-flash")
def _get_openrouter_key() -> str:
    """Lazy-load from DB then env to avoid stale import-time caching."""
    return get_secret("OPENROUTER_API_KEY") or os.getenv("OPENROUTER_API_KEY") or ""

ALLOWED_STATUSES = {"SELECTED", "SKIPPED"}
STATUS_ALIASES = {
    "APPROVED": "SELECTED",
    "CURATED": "SELECTED",
    "ACCEPTED": "SELECTED",
    "REJECTED": "SKIPPED",
    "SKIP": "SKIPPED",
    "SKIPPED": "SKIPPED",
}
SKIP_REASON_ALIASES = {
    # LLM-only: do not alias reasons; pass through what the agent provides.
}

def load_prompt() -> str:
    # Use home_selection_prompt.txt for consistent detailed sentence format
    path = os.path.join(os.path.dirname(__file__), "..", "..", "prompts", "home_selection_prompt.txt")
    path = os.path.abspath(path)
    with open(path, "r", encoding="utf-8") as f:
        return f.read()

_SUB_S3_ATTEMPTED = False  # ensure S3 upload of yesterday's subtitle daily JSONL is attempted once per process


def _subtitle_day() -> str:
    return date.today().isoformat()


def _subtitle_base_dir() -> str:
    # Env override; default logs/subtitle
    base = (os.getenv("SUBTITLE_LOG_DIR") or os.path.join("logs", "subtitle")).strip()
    return base or os.path.join("logs", "subtitle")


def _subtitle_daily_jsonl_path() -> str:
    base_dir = _subtitle_base_dir()
    try:
        os.makedirs(base_dir, exist_ok=True)
    except Exception:
        pass
    return os.path.join(base_dir, f"{_subtitle_day()}.jsonl")


def _subtitle_daily_plaintext_path() -> str:
    base_dir = _subtitle_base_dir()
    try:
        os.makedirs(base_dir, exist_ok=True)
    except Exception:
        pass
    return os.path.join(base_dir, f"{_subtitle_day()}.log")


def _maybe_upload_previous_subtitle_log_to_s3() -> None:
    """
    If AWS_S3_BUCKET is set, upload yesterday's subtitle daily JSONL to S3.
    Env:
      - AWS_S3_BUCKET (required to enable)
      - AWS_REGION / AWS_DEFAULT_REGION (optional)
      - S3_SUBTITLE_LOGS_PREFIX (default: logs/subtitle)
      - S3_SET_PUBLIC_READ (truthy to set ACL=public-read)
      - DELETE_LOCAL_SUBTITLE_LOGS (truthy to remove yesterday's local file after successful upload)
    Soft-fail on all errors.
    """
    bucket = os.getenv("AWS_S3_BUCKET")
    if not bucket:
        return
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    prefix = (os.getenv("S3_SUBTITLE_LOGS_PREFIX", "logs/subtitle") or "logs/subtitle").strip("/")
    local_dir = _subtitle_base_dir()
    yday = (date.today() - timedelta(days=1)).isoformat()
    local_path = os.path.join(local_dir, f"{yday}.jsonl")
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
        if (os.getenv("DELETE_LOCAL_SUBTITLE_LOGS", "false").strip().lower() in {"1", "true", "yes", "on"}):
            try:
                os.remove(local_path)
            except Exception:
                pass
    except Exception:
        try:
            logging.getLogger("subtitle").debug("S3 upload for subtitle daily log failed", exc_info=True)
        except Exception:
            pass


def _subtitle_jsonl_log(obj: dict) -> None:
    global _SUB_S3_ATTEMPTED
    if not _SUB_S3_ATTEMPTED:
        try:
            _maybe_upload_previous_subtitle_log_to_s3()
        except Exception:
            pass
        _SUB_S3_ATTEMPTED = True
    path = _subtitle_daily_jsonl_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except Exception:
        path = os.path.basename(path)
    try:
        rec = obj if isinstance(obj, dict) else {"data": obj}
        if "ts" not in rec:
            rec = {"ts": datetime.now(timezone.utc).isoformat(), **rec}
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _subtitle_logger() -> logging.Logger:
    logger = logging.getLogger("subtitle")
    if not logger.handlers:
        try:
            daily_path = _subtitle_daily_plaintext_path()
            os.makedirs(os.path.dirname(daily_path), exist_ok=True)
            fh = logging.FileHandler(daily_path)
            fh.setLevel(logging.INFO)
            fh.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
            logger.addHandler(fh)
        except Exception:
            # avoid hard failure on logging setup
            pass
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger

def _selection_logger() -> logging.Logger:
    """
    File logger for selection agent I/O (request/response/decisions) to logs/selection.log
    """
    logger = logging.getLogger("selection")
    if not logger.handlers:
        try:
            base_dir = (os.getenv("SELECTION_PLAINTEXT_LOG_DIR") or os.path.join("logs", "selection")).strip() or os.path.join("logs", "selection")
            os.makedirs(base_dir, exist_ok=True)
            daily_text_path = os.path.join(base_dir, f"{date.today().isoformat()}.log")
            fh = logging.FileHandler(daily_text_path)
            fh.setLevel(logging.INFO)
            fh.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
            logger.addHandler(fh)
        except Exception:
            # avoid hard failure on logging setup
            pass
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


_SEL_S3_ATTEMPTED = False  # ensure S3 upload of yesterday's daily JSONL is attempted once per process


def _selection_daily_jsonl_path() -> str:
    day = date.today().isoformat()
    base_dir = (os.getenv("SELECTION_LOG_DIR") or os.path.join("logs", "selection")).strip() or os.path.join("logs", "selection")
    try:
        os.makedirs(base_dir, exist_ok=True)
    except Exception:
        pass
    return os.path.join(base_dir, f"{day}.jsonl")


def _maybe_upload_previous_selection_log_to_s3() -> None:
    bucket = os.getenv("AWS_S3_BUCKET")
    if not bucket:
        return
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    prefix = (os.getenv("S3_SELECTION_LOGS_PREFIX", "logs/selection") or "logs/selection").strip("/")
    local_dir = os.getenv("SELECTION_LOG_DIR") or os.path.join("logs", "selection")
    yday = (date.today() - timedelta(days=1)).isoformat()
    local_path = os.path.join(local_dir, f"{yday}.jsonl")
    if not os.path.isfile(local_path):
        return
    s3_key = f"{prefix}/{yday}.jsonl"
    try:
        import boto3  # type: ignore
        s3 = boto3.client("s3", region_name=region) if region else boto3.client("s3")
        extra: dict = {"ContentType": "application/json"}
        if (os.getenv("S3_SET_PUBLIC_READ", "false").strip().lower() in {"1", "true", "yes", "on"}):
            extra["ACL"] = "public-read"
        with open(local_path, "rb") as fh:
            s3.put_object(Bucket=bucket, Key=s3_key, Body=fh, **extra)
        if (os.getenv("DELETE_LOCAL_SELECTION_LOGS", "false").strip().lower() in {"1", "true", "yes", "on"}):
            try:
                os.remove(local_path)
            except Exception:
                pass
    except Exception:
        try:
            _selection_logger().debug("S3 upload for selection daily log failed", exc_info=True)
        except Exception:
            pass


def _selection_jsonl_log(obj: dict) -> None:
    global _SEL_S3_ATTEMPTED
    if not _SEL_S3_ATTEMPTED:
        try:
            _maybe_upload_previous_selection_log_to_s3()
        except Exception:
            pass
        _SEL_S3_ATTEMPTED = True
    path = _selection_daily_jsonl_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except Exception:
        path = os.path.basename(path)
    try:
        rec = obj if isinstance(obj, dict) else {"data": obj}
        if "ts" not in rec:
            rec = {"ts": datetime.now(timezone.utc).isoformat(), **rec}
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def duplicate_checker(conn, title: str, video_id: str) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) FROM videos WHERE title = %s AND yt_video_id <> %s",
            (title, video_id)
        )
        return cur.fetchone()[0] > 0

def ai_content_checker(text: str) -> bool:
    # LLM-only mode: heuristic disabled (no hardcoded keywords).
    return False

def video_updater(conn, video_id: str, status: str, skip_reason: str | None, select_reason: str | None = None):
    """
    Update a single video's status/skip_reason/reason safely inside the current transaction.
    Uses a SAVEPOINT so a single failure won't abort the entire batch transaction.
    Note: select_reason is stored in the 'reason' column, skip_reason in the 'skip_reason' column.
    """
    with conn.cursor() as cur:
        # Establish a savepoint to isolate this statement
        savepoint_name = "sp_video_upd"
        try:
            cur.execute(f"SAVEPOINT {savepoint_name}")
        except Exception:
            # Some drivers/settings may not support savepoints; proceed best-effort
            pass
        try:
            cur.execute(
                """
                UPDATE videos SET status = %s::video_status,
                                  skip_reason = %s,
                                  reason = %s,
                                  updated_at = NOW()
                WHERE yt_video_id = %s
                """,
                (status, skip_reason, select_reason, video_id)
            )
        except Exception:
            # Roll back to savepoint so the transaction remains usable for subsequent updates
            try:
                cur.execute(f"ROLLBACK TO SAVEPOINT {savepoint_name}")
            except Exception:
                # If rollback to savepoint fails, the caller will handle/log and the batch will proceed to next batch after commit
                pass
            raise
        finally:
            # Release the savepoint (ignore errors if already rolled back)
            try:
                cur.execute(f"RELEASE SAVEPOINT {savepoint_name}")
            except Exception:
                pass

def fetch_new_videos(conn):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT v.yt_video_id, v.title, v.description, v.language,
                   v.duration_sec, v.view_count, v.published_at,
                   COALESCE(c.channel_type, 'unknown') AS channel_type
            FROM videos v
            LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
            WHERE v.status = 'NEW'
            """
        )
        return cur.fetchall()


def _sanitize_video_id_token(token: str) -> str:
    clean = token.strip().strip('"').strip("'")
    if "&" in clean:
        clean = clean.split("&", 1)[0]
    if "?" in clean:
        clean = clean.split("?", 1)[0]
    return clean


def _normalize_status(value: str | None) -> str | None:
    if not value:
        return None
    token = value.strip().upper()
    token = STATUS_ALIASES.get(token, token)
    return token if token in ALLOWED_STATUSES else None


def _normalize_reason(value: str | None) -> str | None:
    """
    Normalize reason fields (skip_reason/select_reason):
      - Treat null-like tokens as None
      - Keep original sentence format (no snake_case conversion)
      - Trim whitespace and limit to 200 characters
    """
    if value is None:
        return None
    token = value.strip()
    if not token:
        return None
    if token.lower() in {"none", "null", "n/a", "na"}:
        return None
    # Limit to 200 characters as per home selection prompt requirements
    return token[:200] if token else None


def download_subtitle_for_video(
    video_id: str,
    out_dir: Path = Path("./downloads"),
    *,
    throttle: str = "batch",
) -> str | None:
    """
    Download YouTube subtitles for a single video with retries, cookies, and timedtext fallback.
    Saves as downloads/VIDEO_ID.srt (or language/captions variants). Returns final path on success.

    ``throttle`` selects the global rate-limit bucket: "interactive" for live AI PIS
    user-query paths (M3) and "batch" for cron / selector / backfill paths. Also
    consults the 429 circuit breaker — when open, callers should fall back to
    a non-yt-dlp source.
    """
    out_dir.mkdir(parents=True, exist_ok=True)

    # ── Cache short-circuit (local) ────────────────────────────────────────
    # If we already have a usable SRT on disk, skip yt-dlp entirely. This is
    # the single biggest YouTube ban-risk reduction: M3 + selector + backfill
    # all funnel through here, so re-runs do not re-hit youtube.com.
    try:
        if (get_setting_value("SRT_USE_CACHE", "true") or "true").strip().lower() in {"1", "true", "yes", "on"}:
            min_bytes = 200
            try:
                min_bytes = int(get_setting_value("SRT_MIN_BYTES", "200") or 200)
            except Exception:
                min_bytes = 200
            existing = out_dir / f"{video_id}.srt"
            if existing.is_file() and existing.stat().st_size >= min_bytes:
                try:
                    _subtitle_jsonl_log({"event": "subtitle.cache.hit", "video_id": video_id, "path": str(existing), "size": existing.stat().st_size})
                except Exception:
                    pass
                return str(existing)
    except Exception:
        # Cache check must never break the download path.
        pass

    # ── S3 fallback ────────────────────────────────────────────────────────
    # srt_backup_cron uploads yesterday's SRTs to S3 and removes them locally.
    # If we're asking for an older video, the file is in S3 — rehydrate it
    # before paying the YouTube ban-risk cost again.
    try:
        from src.services.srt_storage import fetch_srt_from_s3
        s3_path = fetch_srt_from_s3(video_id, out_dir)
        if s3_path:
            try:
                _subtitle_jsonl_log({"event": "subtitle.s3.hit", "video_id": video_id, "path": s3_path})
            except Exception:
                pass
            return s3_path
    except Exception:
        # S3 fallback is best-effort; never break the download path.
        pass

    # ── Global throttle + 429 circuit breaker ───────────────────────────────
    try:
        from src.services import srt_throttle
        if throttle == "interactive":
            srt_throttle.acquire_interactive()
        else:
            srt_throttle.acquire_batch()
        breaker_open = srt_throttle.is_open()
    except Exception:
        breaker_open = False

    if breaker_open:
        # Skip yt-dlp during cooldown; let the timedtext fallback try and, if
        # it fails, return None so the caller can try its own RapidAPI fallback.
        try:
            _subtitle_jsonl_log({"event": "subtitle.ytdlp.skipped_circuit_open", "video_id": video_id})
        except Exception:
            pass

    try:
        import yt_dlp  # type: ignore
    except Exception as e:
        print(f"yt_dlp not available for subtitle download: {e}")
        try:
            _subtitle_jsonl_log({"event": "subtitle.ytdlp.missing", "error": str(e), "video_id": video_id})
        except Exception:
            pass
        return None

    url = f"https://www.youtube.com/watch?v={video_id}"
    sublogger = logging.getLogger("subtitle")

    # Languages from env (default: en). Accept comma separated, e.g. "en,hi"
    langs = [x.strip() for x in (os.getenv("CAPTIONS_LANGS", "en") or "en").split(",") if x.strip()]

    ydl_opts = {
        "skip_download": True,
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitlesformat": "srt",
        "convertsubs": "srt",
        "subtitleslangs": langs,
        "outtmpl": str(out_dir / "%(id)s.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "ignore_no_formats_error": True,
        "check_formats": False,
        "allow_unplayable_formats": True,
    }

    # Use Node.js runtime if available (required by newer yt-dlp for YouTube extraction)
    if os.getenv("USE_NODE_YTDLP", "").lower() in ("true", "1", "yes"):
        ydl_opts["js_runtimes"] = {"nodejs": {}}

    # Pass cookies if available to reduce 429/consent issues
    cookies_file = os.getenv("YT_COOKIES_FILE")
    if cookies_file and os.path.exists(cookies_file):
        ydl_opts["cookiefile"] = cookies_file

    # Retry with exponential backoff when 429 occurs.
    # Skip the yt-dlp loop entirely if the global circuit breaker is open
    # (sustained 429s recently) — go straight to the timedtext fallback so we
    # don't pile more pressure on YouTube from this IP.
    attempts = 0 if breaker_open else int(os.getenv("SUBTITLE_DOWNLOAD_RETRIES", "1"))
    attempt_range = range(1, max(1, attempts) + 1) if attempts > 0 else range(0)
    for attempt in attempt_range:
        try:
            if sublogger:
                try:
                    sublogger.info(f"subtitle.ytdlp.attempt video_id={video_id} attempt={attempt}")
                except Exception:
                    pass
            try:
                _subtitle_jsonl_log({"event": "subtitle.ytdlp.attempt", "video_id": video_id, "attempt": attempt})
            except Exception:
                pass
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:  # type: ignore[attr-defined]
                ydl.download([url])

            final = out_dir / f"{video_id}.srt"
            if final.exists():
                try:
                    _subtitle_jsonl_log({"event": "subtitle.ytdlp.success", "video_id": video_id, "path": str(final)})
                except Exception:
                    pass
                return str(final)

            # Some setups produce language-suffixed files, e.g. VIDEO_ID.en.srt
            try:
                candidates = sorted(out_dir.glob(f"{video_id}*.srt"))
                if candidates:
                    src = candidates[0]
                    try:
                        src.replace(final)
                    except Exception:
                        import shutil
                        shutil.copy2(str(src), str(final))
                    try:
                        _subtitle_jsonl_log({"event": "subtitle.ytdlp.candidate_renamed", "video_id": video_id, "from": str(src), "to": str(final)})
                    except Exception:
                        pass
                    return str(final)
            except Exception:
                pass

            # If we got here, yt-dlp ran but produced no .srt. Break to timedtext fallback.
            break

        except Exception as e:
            msg = str(e)
            if "429" in msg or "Too Many Requests" in msg:
                # Notify the global breaker so other call sites also back off.
                try:
                    from src.services import srt_throttle
                    srt_throttle.note_429()
                except Exception:
                    pass
                wait = min(30, 2 ** attempt * 2 + random.uniform(0.5, 1.5))
                if sublogger:
                    try:
                        sublogger.warning(f"subtitle.ytdlp.429 video_id={video_id} attempt={attempt} backoff={wait:.1f}s")
                    except Exception:
                        pass
                try:
                    _subtitle_jsonl_log({"event": "subtitle.ytdlp.429", "video_id": video_id, "attempt": attempt, "backoff_sec": round(wait, 1)})
                except Exception:
                    pass
                time.sleep(wait)
                continue
            else:
                if sublogger:
                    try:
                        sublogger.error(f"subtitle.ytdlp.error video_id={video_id} error={msg}")
                    except Exception:
                        pass
                try:
                    _subtitle_jsonl_log({"event": "subtitle.ytdlp.error", "video_id": video_id, "error": msg})
                except Exception:
                    pass
                # Non-429 error: proceed to timedtext fallback
                break

    # Timedtext fallback (official then auto-generated)
    try:
        from src.pipeline.youtube_transcriber.scripts.download_youtube_captions import (  # type: ignore
            _download_timedtext,
            _convert_vtt_file_to_srt,
            _move_to_final_caption,
        )
        # Expand langs: include regional wildcard e.g. en,en.*
        sub_langs = []
        seen = set()
        for lang in langs:
            for v in (lang, f"{lang}.*"):
                if v not in seen:
                    sub_langs.append(v)
                    seen.add(v)

        vtt_or_srt = _download_timedtext(video_id, out_dir, sub_langs, auto=False)
        if not vtt_or_srt:
            vtt_or_srt = _download_timedtext(video_id, out_dir, sub_langs, auto=True)

        if vtt_or_srt:
            final_path = vtt_or_srt
            try:
                # If we got a VTT, try to convert to SRT and move to canonical captions path
                if final_path.suffix == ".vtt":
                    srt_conv = _convert_vtt_file_to_srt(final_path)
                    if srt_conv and srt_conv.exists():
                        final_path = _move_to_final_caption(out_dir, video_id, srt_conv)
                # Prefer canonical downloads/VIDEO_ID.srt when possible
                final = out_dir / f"{video_id}.srt"
                if final_path != final and Path(final_path).exists():
                    try:
                        Path(final_path).replace(final)
                    except Exception:
                        import shutil
                        shutil.copy2(str(final_path), str(final))
                        try:
                            Path(final_path).unlink(missing_ok=True)
                        except Exception:
                            pass
                if sublogger:
                    try:
                        sublogger.info(f"subtitle.timedtext.success video_id={video_id} path={final if final.exists() else final_path}")
                    except Exception:
                        pass
                try:
                    _subtitle_jsonl_log({"event": "subtitle.timedtext.success", "video_id": video_id, "path": str(final if final.exists() else final_path)})
                except Exception:
                    pass
                return str(final if final.exists() else final_path)
            except Exception as e:
                if sublogger:
                    try:
                        sublogger.error(f"subtitle.timedtext.error video_id={video_id} error={e}")
                    except Exception:
                        pass
                try:
                    _subtitle_jsonl_log({"event": "subtitle.timedtext.error", "video_id": video_id, "error": str(e)})
                except Exception:
                    pass
                # Even if conversion fails, return whatever we got
                return str(final_path)
    except Exception as e:
        if sublogger:
            try:
                sublogger.error(f"subtitle.timedtext.import_error video_id={video_id} error={e}")
            except Exception:
                pass
        try:
            _subtitle_jsonl_log({"event": "subtitle.timedtext.import_error", "video_id": video_id, "error": str(e)})
        except Exception:
            pass

    return None


def _parse_plaintext_decisions(content: str) -> list[dict]:
    decisions: list[dict] = []
    current: dict[str, str] = {}
    for raw_line in content.splitlines():
        line = raw_line.strip(" -*\t")
        if not line:
            continue

        id_match = re.match(r"(?:\d+\.\s*)?Video ID:\s*(.+)", line, re.IGNORECASE)
        if id_match:
            if current and current.get("status"):
                decisions.append(current)
            current = {}
            raw_id = id_match.group(1)
            video_id = _sanitize_video_id_token(raw_id)
            current["videoId"] = video_id
            continue

        title_match = re.match(
            r'(?:\d+\.\s*)?Video (?:with )?title\s*["“](.+?)["”]',
            line,
            re.IGNORECASE,
        )
        if title_match:
            if current and current.get("status"):
                decisions.append(current)
            current = {}
            current["title"] = title_match.group(1).strip()
            continue

        status_match = re.match(
            r"(?:-?\s*)Status:\s*\*{0,2}([A-Z_]+)\*{0,2}",
            line,
            re.IGNORECASE,
        )
        if not status_match:
            status_match = re.match(
                r"(?:-?\s*)Decision:\s*\*{0,2}([A-Z_]+)\*{0,2}",
                line,
                re.IGNORECASE,
            )
        if status_match:
            current["status"] = status_match.group(1).upper()
            reason_inline = re.search(r"Reason:\s*([A-Z_]+)", line, re.IGNORECASE)
            if reason_inline:
                current["skip_reason"] = reason_inline.group(1).upper()
            continue

        skip_match = re.match(r"(?:-?\s*)Skip Reason:\s*(.+)", line, re.IGNORECASE)
        if skip_match:
            skip_value = skip_match.group(1).strip().strip('"').strip("'")
            if skip_value.lower() in {"null", "none", "n/a", ""}:
                current["skip_reason"] = None
            else:
                current["skip_reason"] = skip_value
            continue

        select_match = re.match(r"(?:-?\s*)Select Reason:\s*(.+)", line, re.IGNORECASE)
        if select_match:
            select_value = select_match.group(1).strip().strip('"').strip("'")
            if select_value.lower() in {"null", "none", "n/a", ""}:
                current["select_reason"] = None
            else:
                current["select_reason"] = select_value
            continue
    if current and current.get("status"):
        decisions.append(current)
    return decisions

def _extract_partial_json_array(content: str) -> list[dict]:
    """
    Robustly extract as many top-level JSON objects as possible from a string that
    is intended to be a JSON array but may be wrapped with extra text or truncated
    (e.g., due to max-tokens). We scan for balanced {...} objects outside strings
    and json.loads() each snippet independently. Trailing incomplete objects are ignored.
    Returns [] if nothing valid is found.
    """
    results: list[dict] = []
    in_string = False
    esc = False
    depth = 0
    obj_start: int | None = None

    for i, ch in enumerate(content):
        if in_string:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_string = False
            continue

        if ch == '"':
            in_string = True
            continue

        if ch == "{":
            if depth == 0:
                obj_start = i
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and obj_start is not None:
                    snippet = content[obj_start : i + 1]
                    try:
                        obj = json.loads(snippet)
                        if isinstance(obj, dict):
                            results.append(obj)
                    except Exception:
                        # Ignore malformed snippets; continue scanning
                        pass
                    finally:
                        obj_start = None

    return results

def _extract_decision_objects_from_wrapper(content: str) -> list[dict]:
    """
    Extract as many complete JSON objects as possible from a decisions array
    inside an object wrapper like: { "decisions": [ {...}, {...}, ... ] }
    Works even if the array is truncated (e.g., finish_reason = length).
    """
    try:
        s = str(content or "")
    except Exception:
        return []

    # Locate the decisions array start
    key_idx = s.find('"decisions"')
    if key_idx == -1:
        return []
    arr_start = s.find('[', key_idx)
    if arr_start == -1:
        return []

    # Scan forward to collect complete top-level objects within the array
    results: list[dict] = []
    in_string = False
    esc = False
    brace_depth = 0  # depth for {...}
    bracket_level = 1  # we are inside the decisions [ ... ]
    obj_start: int | None = None

    i = arr_start + 1  # start after '['
    while i < len(s):
        ch = s[i]
        if in_string:
            if esc:
                esc = False
            elif ch == '\\':
                esc = True
            elif ch == '"':
                in_string = False
            i += 1
            continue

        if ch == '"':
            in_string = True
            i += 1
            continue
        if ch == '[':
            bracket_level += 1
            i += 1
            continue
        if ch == ']':
            bracket_level -= 1
            if bracket_level <= 0:
                # end of decisions array
                break
            i += 1
            continue
        if ch == '{':
            if brace_depth == 0:
                obj_start = i
            brace_depth += 1
            i += 1
            continue
        if ch == '}':
            if brace_depth > 0:
                brace_depth -= 1
                if brace_depth == 0 and obj_start is not None:
                    snippet = s[obj_start : i + 1]
                    try:
                        obj = json.loads(snippet)
                        if isinstance(obj, dict):
                            results.append(obj)
                    except Exception:
                        pass
                    finally:
                        obj_start = None
            i += 1
            continue
        i += 1

    return results
def call_llm(prompt: str, videos: list[dict]) -> list[dict]:
    """
    Sends prompt + video data to the LLM and returns parsed JSON decisions.
    """
    # Allow increasing token budget via env to avoid truncation, default to 2048
    try:
        MAX_TOKENS = int(os.getenv("SELECTION_MAX_TOKENS", "2048"))
    except Exception:
        MAX_TOKENS = 2048

    input_payload = {
        "model": MODEL_NAME,
        "messages": [
            {"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(videos)}
        ],
        "temperature": 0,
        "max_tokens": MAX_TOKENS,
        "top_p": 1.0,
        "n": 1,
        "response_format": {"type": "json_object"},
        # Gemini 3 Flash: request summarized reasoning trace and deeper thinking level
        "include_thoughts": True,
        "thinking_level": "high",
    }
    headers = {
        "Authorization": f"Bearer {_get_openrouter_key()}",
        "Content-Type": "application/json"
    }
    # Log LLM request (model + messages only; no secrets)
    try:
        _sel_logger = _selection_logger()
        _sel_payload = {"model": MODEL_NAME, "messages": input_payload["messages"]}
        _sel_logger.info("selection.request %s", json.dumps(_sel_payload, ensure_ascii=False))
        _selection_jsonl_log({"event": "selection.request", "payload": _sel_payload})
    except Exception:
        pass
    # Apply HTTP timeouts to avoid server hangs when OpenRouter stalls.
    # - Connect timeout: 10s
    # - Read timeout: OPENROUTER_HTTP_TIMEOUT_SEC (default 120s)
    try:
        READ_TIMEOUT = int(os.getenv("OPENROUTER_HTTP_TIMEOUT_SEC", "120"))
    except Exception:
        READ_TIMEOUT = 120
    t0 = time.time()
    try:
        resp = requests.post(
            OPENROUTER_API_URL,
            headers=headers,
            json=input_payload,
            timeout=(10, READ_TIMEOUT),
        )
    except requests.exceptions.Timeout:
        # Log and fail-safe return, so upstream server route can complete the request
        try:
            _selection_logger().error("selection.http_timeout timeout_read_sec=%s", READ_TIMEOUT)
        except Exception:
            pass
        print(f"OpenRouter API timeout after {READ_TIMEOUT}s")
        return []
    elapsed_ms = int((time.time() - t0) * 1000)
    try:
        resp.raise_for_status()
    except requests.exceptions.HTTPError:
        # Log full response for debugging bad requests
        try:
            _selection_logger().error("selection.http_error status=%s body=%s", resp.status_code, resp.text)
        except Exception:
            pass
        track_llm_usage(module="video_selection_agent", step_label="select_videos", model=MODEL_NAME,
                        http_status=resp.status_code, latency_ms=elapsed_ms, error=f"HTTP {resp.status_code}")
        print(f"OpenRouter API error {resp.status_code}: {resp.text}")
        raise

    raw_text = resp.text
    try:
        track_llm_usage(module="video_selection_agent", step_label="select_videos", model=MODEL_NAME,
                        http_status=resp.status_code, latency_ms=elapsed_ms, **extract_usage(resp.json()))
    except Exception:
        pass
    try:
        _selection_logger().info("selection.response %s", raw_text)
        _selection_jsonl_log({"event": "selection.response", "chars": len(raw_text or ""), "preview": (raw_text or "")[:2000]})
    except Exception:
        pass
    if not raw_text or not raw_text.strip():
        raise RuntimeError("OpenRouter API returned an empty response body.")

    # Decode JSON response safely, fall back to raw text parsing if necessary
    try:
        data = json.loads(raw_text)
    except ValueError:
        print(f"Failed to decode JSON response: {raw_text}")
        decisions = _parse_plaintext_decisions(raw_text)
        if decisions:
            try:
                _selection_logger().info("selection.decisions %s", json.dumps({"decisions": decisions, "fallback": True}, ensure_ascii=False))
            except Exception:
                pass
            log_agent_io("video_selection", input_payload, {"decisions": decisions, "fallback": True}, collection_id=None)
            return decisions
        raise

    # Extract the LLM message content
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError) as e:
        print(f"Unexpected response structure: {data}")
        raise

    # Helper: strip Markdown code fences (``` or ```json)
    def _strip_code_fences(text: str) -> str:
        s = str(text or "")
        t = s.strip()
        if t.startswith("```"):
            # remove first fence line
            lines = t.splitlines()
            # drop first line
            body = "\n".join(lines[1:])
            # remove trailing fence if present
            if body.strip().endswith("```"):
                body = body.rsplit("```", 1)[0]
            return body.strip()
        return s

    content = _strip_code_fences(content)

    # First: try to parse full JSON (object or array)
    try:
        parsed = json.loads(content)
        # The home selection prompt returns {"decisions": [...]} format
        if isinstance(parsed, dict) and isinstance(parsed.get("decisions"), list):
            decisions = parsed.get("decisions") or []
            try:
                _selection_logger().info("selection.decisions %s", json.dumps({"decisions": decisions, "objectWrapper": True}, ensure_ascii=False))
            except Exception:
                pass
            _selection_jsonl_log({"event": "selection.decisions", "objectWrapper": True, "count": len(decisions), "decisions": decisions})
            log_agent_io("video_selection", input_payload, {"decisions": decisions, "objectWrapper": True}, collection_id=None)
            return decisions
        # Or if it's already a list of decision objects (fallback for old format)
        if isinstance(parsed, list):
            decisions = parsed
            try:
                _selection_logger().info("selection.decisions %s", json.dumps({"decisions": decisions}, ensure_ascii=False))
            except Exception:
                pass
            _selection_jsonl_log({"event": "selection.decisions", "count": len(decisions), "decisions": decisions})
            log_agent_io("video_selection", input_payload, {"decisions": decisions}, collection_id=None)
            return decisions
    except Exception:
        # continue to regex-based extraction
        pass

    # If still not JSON, attempt to extract a decisions array from an object wrapper
    try:
        m = re.search(r'"decisions"\s*:\s*(\[\s*\{.*?\}\s*\])', content, re.DOTALL)
        if m:
            arr_txt = m.group(1)
            decisions = json.loads(arr_txt)
            try:
                _selection_logger().info("selection.decisions %s", json.dumps({"decisions": decisions, "extracted": True}, ensure_ascii=False))
            except Exception:
                pass
            _selection_jsonl_log({"event": "selection.decisions", "extracted": True, "count": len(decisions), "decisions": decisions})
            log_agent_io("video_selection", input_payload, {"decisions": decisions, "extracted": True}, collection_id=None)
            return decisions
    except Exception:
        pass

    # Truncated wrapper: extract decision objects individually from array
    try:
        objs = _extract_decision_objects_from_wrapper(content)
        if objs:
            try:
                _selection_logger().info("selection.decisions %s", json.dumps({"decisions": objs, "truncatedWrapper": True}, ensure_ascii=False))
            except Exception:
                pass
            _selection_jsonl_log({"event": "selection.decisions", "truncatedWrapper": True, "count": len(objs), "decisions": objs})
            log_agent_io("video_selection", input_payload, {"decisions": objs, "truncatedWrapper": True}, collection_id=None)
            return objs
    except Exception:
        pass

    # Attempt to isolate pure JSON array in case of extra text
    match = re.search(r'(\[\s*\{.*\}\s*\])', content, re.DOTALL)
    if match:
        content = match.group(1)

    # Parse JSON from the content
    try:
        decisions = json.loads(content)
        try:
            _selection_logger().info("selection.decisions %s", json.dumps({"decisions": decisions}, ensure_ascii=False))
        except Exception:
            pass
        _selection_jsonl_log({"event": "selection.decisions", "count": len(decisions), "decisions": decisions})
        log_agent_io("video_selection", input_payload, {"decisions": decisions}, collection_id=None)
        return decisions
    except ValueError:
        # Attempt deprecated fallback extraction
        match = re.search(r'\[.*\]', content, re.DOTALL)
        if match:
            try:
                decisions = json.loads(match.group(0))
                try:
                    _selection_logger().info("selection.decisions %s", json.dumps({"decisions": decisions, "fallback": True}, ensure_ascii=False))
                except Exception:
                    pass
                _selection_jsonl_log({"event": "selection.decisions", "fallback": True, "count": len(decisions), "decisions": decisions})
                log_agent_io("video_selection", input_payload, {"decisions": decisions, "fallback": True}, collection_id=None)
                return decisions
            except ValueError:
                pass

        # Best-effort partial JSON extraction when the response is truncated (MAX_TOKENS)
        partial_items = _extract_partial_json_array(content)
        if partial_items:
            try:
                _selection_logger().info("selection.decisions %s", json.dumps({"decisions": partial_items, "fallback": True, "partial": True}, ensure_ascii=False))
            except Exception:
                pass
            _selection_jsonl_log({"event": "selection.decisions", "fallback": True, "partial": True, "count": len(partial_items), "decisions": partial_items})
            log_agent_io("video_selection", input_payload, {"decisions": partial_items, "fallback": True, "partial": True}, collection_id=None)
            return partial_items

        # Fallback: parse plaintext decisions (numbered or bullet lists)
        decisions = _parse_plaintext_decisions(content)
        if decisions:
            try:
                _selection_logger().info("selection.decisions %s", json.dumps({"decisions": decisions, "fallback": True}, ensure_ascii=False))
            except Exception:
                pass
            _selection_jsonl_log({"event": "selection.decisions", "fallback": True, "count": len(decisions), "decisions": decisions})
            log_agent_io("video_selection", input_payload, {"decisions": decisions, "fallback": True}, collection_id=None)
            return decisions
        print(f"Failed to parse JSON content from LLM: {content}")
        print(f"Full response text: {resp.text}")
        return []

def run_agent():
    with get_bg_connection() as conn:
        prompt = load_prompt()
        videos = fetch_new_videos(conn)
        if not videos:
            print("No new videos to process.")
            return

        # Process decisions in manageable batches to avoid model truncation issues
        try:
            BATCH_SIZE = int(os.getenv("SELECTION_BATCH_SIZE", "40"))
        except Exception:
            BATCH_SIZE = 40

        processed = 0
        selected_ids: list[str] = []

        total_batches = (len(videos) + max(1, BATCH_SIZE) - 1) // max(1, BATCH_SIZE)
        for batch_index in range(0, len(videos), BATCH_SIZE):
            batch = videos[batch_index: batch_index + BATCH_SIZE]

            title_map: defaultdict[str, list[dict]] = defaultdict(list)
            remaining_queue: list[dict] = []
            for video in batch:
                normalized_title = (video.get("title") or "").strip().lower()
                if normalized_title:
                    title_map[normalized_title].append(video)
                remaining_queue.append(video)

            # Convert batch to home selection prompt format
            formatted_batch = []
            for video in batch:
                # Compute view velocity: views per day since publish (T1-5)
                _view_velocity = None
                try:
                    _vc = video.get("view_count")
                    _pub = video.get("published_at")
                    if _vc is not None and _pub is not None:
                        if isinstance(_pub, datetime):
                            _pub_aware = _pub.replace(tzinfo=timezone.utc) if _pub.tzinfo is None else _pub
                        else:
                            _pub_aware = datetime.fromisoformat(str(_pub)).replace(tzinfo=timezone.utc)
                        _days = max((datetime.now(timezone.utc) - _pub_aware).days, 1)
                        _view_velocity = round(int(_vc) / _days, 1)
                except Exception:
                    pass
                formatted_video = {
                    "videoId": video["yt_video_id"],
                    "title": video.get("title"),
                    "description": video.get("description", ""),
                    "language": video.get("language", "en"),
                    "durationSec": video.get("duration_sec"),
                    "channelId": None,  # Not available in subscription context
                    "rankPosition": None,  # Not applicable for subscriptions
                    "heuristicSelected": False,  # Default for subscriptions
                    "heuristicSkipReason": None,
                    "aiRelevanceScore": None,
                    "trendProbability": None,
                    "channelFollowStatus": None,
                    "viewCount": video.get("view_count"),
                    "viewVelocity": _view_velocity,
                    "badges": [],
                    "watchUrl": None,
                    "notes": None,
                    "channelType": video.get("channel_type") or None,
                    # T4-10: promotional hint for official_company channels
                    "contentOrigin": "promotional" if (video.get("channel_type") or "") == "official_company" else None,
                }
                formatted_batch.append(formatted_video)

            decisions = call_llm(prompt, formatted_batch)
            if not decisions:
                print(f"Batch {batch_index // BATCH_SIZE + 1}/{total_batches}: no decisions from LLM.")
                # Continue to next batch; LLM-only mode: no heuristic fallback
                continue

            decided_ids_batch: set[str] = set()

            for dec in decisions:
                raw_video_id = dec.get("videoId") or dec.get("video_id")
                resolved_video = None

                if raw_video_id:
                    video_id = _sanitize_video_id_token(str(raw_video_id))
                    # Direct match first
                    resolved_video = next(
                        (v for v in batch if v["yt_video_id"] == video_id),
                        None,
                    )
                    # Fuzzy fallback for minor LLM typos (e.g., 1-2 char mistakes)
                    if not resolved_video and len(video_id) == 11:
                        try:
                            def _hamming(a: str, b: str) -> int:
                                if len(a) != len(b):
                                    return 99
                                return sum(1 for x, y in zip(a, b) if x != y)
                            candidates = [
                                (v, _hamming(video_id, v["yt_video_id"]))
                                for v in batch
                                if isinstance(v.get("yt_video_id"), str) and len(v["yt_video_id"]) == len(video_id)
                            ]
                            candidates.sort(key=lambda t: t[1])
                            if candidates and candidates[0][1] <= 2:
                                resolved_video = candidates[0][0]
                                try:
                                    _selection_logger().warning(
                                        "selection.id_fuzzy_match provided=%s resolved=%s dist=%d",
                                        video_id, resolved_video["yt_video_id"], candidates[0][1]
                                    )
                                except Exception:
                                    pass
                        except Exception:
                            # Best-effort only; continue with other strategies
                            pass
                else:
                    title = dec.get("title") or dec.get("videoTitle")
                    if title:
                        normalized_title = title.strip().lower()
                        bucket = title_map.get(normalized_title, [])
                        if bucket:
                            resolved_video = bucket.pop(0)
                    if not resolved_video and remaining_queue:
                        resolved_video = remaining_queue.pop(0)

                if not resolved_video:
                    print(f"Skipping decision without resolvable video reference: {dec}")
                    continue

                video_id = resolved_video["yt_video_id"]
                status = _normalize_status(dec.get("status"))
                if not status:
                    print(f"Skipping decision with unsupported status: {dec}")
                    continue
                
                # Handle both skip_reason and select_reason based on status
                skip_reason = None
                select_reason = None
                
                if status == "SELECTED":
                    select_reason = _normalize_reason(dec.get("select_reason"))
                    # If no select_reason provided, use a default as per home selection agent logic
                    if not select_reason:
                        select_reason = "Selected because the title/description indicate AI/tech relevance."
                elif status == "SKIPPED":
                    skip_reason = _normalize_reason(dec.get("skip_reason"))
                    # If no skip_reason provided, use a default as per home selection agent logic  
                    if not skip_reason:
                        skip_reason = "Skipped because it does not appear related to AI/technology."
                
                print(f"Updating {video_id}: status={status}, skip_reason={skip_reason}, select_reason={select_reason}")
                try:
                    video_updater(conn, video_id, status, skip_reason, select_reason)
                except Exception as e:
                    try:
                        _selection_logger().error(
                            "selection.update_error video_id=%s status=%s skip_reason=%s select_reason=%s error=%s",
                            video_id, status, skip_reason, select_reason, e
                        )
                    except Exception:
                        pass
                    # Skip this item and continue processing the rest of the batch
                    continue
                decided_ids_batch.add(video_id)
                if status == "SELECTED":
                    selected_ids.append(video_id)
                processed += 1

            # Commit per batch to persist progress even if later steps fail
            conn.commit()
            print(f"Processed batch {batch_index // BATCH_SIZE + 1}/{total_batches}: "
                  f"decisions={len(decisions)} updated={len(decided_ids_batch)}")

        print(f"Processed {processed} videos across {total_batches} batch(es) (LLM decisions).")

        # Background audio prefetch for SELECTED videos (post-LLM, non-blocking)
        try:
            if selected_ids:
                try:
                    # Lazy import to avoid hard dependency on prefetch in other environments
                    from src.services import audio_prefetch  # type: ignore
                except Exception:
                    audio_prefetch = None  # type: ignore

                if audio_prefetch is not None:
                    # Resolve watch_url per video to pass to the prefetcher (best-effort)
                    watch_by_id: dict[str, str] = {}
                    metadata_by_id: dict[str, dict] = {}
                    try:
                        with conn.cursor(row_factory=dict_row) as cur:
                            cur.execute(
                                """
                                SELECT yt_video_id, watch_url, raw_payload
                                FROM videos
                                WHERE yt_video_id = ANY(%s)
                                """,
                                (selected_ids,),
                            )
                            rows = cur.fetchall() or []
                        for r in rows:
                            try:
                                vid = str(r.get("yt_video_id") or "").strip()
                                wu = (r.get("watch_url") or "").strip()
                                if vid:
                                    if not wu:
                                        wu = f"https://www.youtube.com/watch?v={vid}"
                                    watch_by_id[vid] = wu
                                    rp = r.get("raw_payload") or {}
                                    rapid_meta = rp.get("rapidapi") if isinstance(rp, dict) else None
                                    if rapid_meta:
                                        metadata_by_id[vid] = rapid_meta
                            except Exception:
                                continue
                    except Exception:
                        # Fallback: build minimal map; prefetch will still proceed with constructed watch URLs
                        watch_by_id = {vid: f"https://www.youtube.com/watch?v={vid}" for vid in selected_ids}

                    for vid in selected_ids:
                        try:
                            audio_prefetch.enqueue(vid, watch_by_id.get(vid), metadata_by_id.get(vid))  # type: ignore[attr-defined]
                        except Exception:
                            # Never block selection on prefetch issues
                            continue
        except Exception:
            # Best-effort prefetch; do not interrupt the remaining pipeline
            pass

        # Signal that script generation can start for selected videos
        try:
            s_logger = script_logger()
            log_step(
                s_logger,
                step="script_generation",
                status="READY",
                message="video_selection.completed; script generation can start",
                level="INFO",
                selected_count=len(selected_ids),
                selected_ids=selected_ids[:50],
            )
        except Exception:
            # best-effort logging; never block pipeline
            pass

        # After scraping and selection: download subtitles for SELECTED videos and save in videos.srt_path
        sublogger = _subtitle_logger()
        sublogger.info(f"subtitle.batch total={len(selected_ids)}")
        if selected_ids:
            out_dir = Path("./downloads")
            out_dir.mkdir(exist_ok=True)
            processor = TranscriptProcessor(subtitle_dir=str(out_dir), cleaned_dir=str(Path("./cleaned_subtitles")))
            updated = 0
            for vid in selected_ids:
                try:
                    sublogger.info(f"subtitle.download.start video_id={vid}")
                    # Use the shared, ban-free SRT fetcher (RapidAPI → transcript-api).
                    # No yt-dlp = no 429 storms.
                    from src.agents.srt_fetcher import fetch_srt as _fetch_srt_shared
                    srt_path, _sr_reason, _sr_extras = _fetch_srt_shared(vid)
                    if srt_path:
                        sublogger.info(f"subtitle.download.success video_id={vid} path={srt_path}")
                        with conn.cursor() as cur:
                            cur.execute(
                                """
                                UPDATE videos
                                SET srt_path = %s,
                                    updated_at = NOW()
                                WHERE yt_video_id = %s
                                """,
                                (srt_path, vid),
                            )
                        updated += 1
                        # Process cleaned transcript -> transcripts.subtitle
                        try:
                            sublogger.info(f"subtitle.clean.start video_id={vid}")
                            _res = processor.process_video(vid)
                            sublogger.info(
                                f"subtitle.clean.saved video_id={vid} segments={_res.get('segments')} db_rows={_res.get('db_subtitle_rows')}"
                            )
                        except Exception as pe:
                            sublogger.error(f"subtitle.clean.error video_id={vid} error={pe}")
                            print(f"TranscriptProcessor failed for {vid}: {pe}")
                    else:
                        sublogger.warning(f"subtitle.download.missing video_id={vid}")
                except Exception as e:
                    sublogger.error(f"subtitle.download.error video_id={vid} error={e}")
                    print(f"Subtitle download failed for {vid}: {e}")
            conn.commit()
            print(f"Downloaded subtitles for {updated}/{len(selected_ids)} selected videos.")

if __name__ == "__main__":
    run_agent()
