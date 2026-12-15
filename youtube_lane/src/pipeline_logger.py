from __future__ import annotations

import json
import logging
import os
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional, Dict, Any
from logging import StreamHandler


# Public API:
# - get_logger("pipeline"|"rapid"|"diarization"|"transcription"|"ner"|"script"|"script_generation"|"elevenlab"|"hume")
# - pipeline_logger(), rapid_logger(), diarization_logger(), transcription_logger(), ner_logger(), script_logger(), elevenlab_logger(), hume_logger()
# - log_step(logger, *, session_id=None, video_id=None, step=None, status=None, message=None, **fields)


_LOG_DIR = Path(os.getenv("LOG_DIR") or Path.cwd() / "logs")
_FILE_MAP: Dict[str, str] = {
    "pipeline": "pipeline",
    "rapid": "rapid",
    "diarization": "diarization",
    "transcription": "transcription",
    "ner": "ner",
    # Subscriptions end-to-end run log
    "subscriptions": "subscriptions",
    # Script generation logs
    "script": "script",
    # Backward/explicit alias for services using "yt.script_generation"
    "script_generation": "script",
    # ElevenLabs TTS logs
    "elevenlab": "elevenlab",
    # Hume TTS logs
    "hume": "hume",
    # Channel suggestion API logs
    "channel_suggestion": "channel_suggestion",
    # Subscribe scraping/action logs
    "subscribe": "subscribe",
    # Channel detail scraping logs
    "channel_scraping": "channel_scraping",
    # AI PIS LLM I/O logs (input prompts, responses, thinking tokens)
    "ai_pis": "ai_pis",
    # Profile analyze LLM logs
    "profile_analyze": "profile_analyze",
    # X pipeline job logs — separate file per job type
    "x_main": "x_main",
    "x_growth": "x_growth",
    "x_reddit": "x_reddit",
    # DB connection-pool stats sampler -> logs/db_pool/{date}.log
    "db_pool": "db_pool",
}
_DEFAULT_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

_initialized = False

# Runtime switch to disable file logging entirely (useful when disk is full or logs dir unwritable)
_file_logging_enabled = not (os.getenv("PIPELINE_DISABLE_FILE_LOGS", "false").strip().lower() in ("1", "true", "yes", "on"))
_file_logging_disabled_reason: Optional[str] = None


class _ContextFilter(logging.Filter):
    """
    Ensures 'session' and 'video' fields exist on every record for formatting.

    Use like:
      logger.info("...", extra={"session": session_id, "video": video_id})
    """
    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "session"):
            record.session = "-"
        if not hasattr(record, "video"):
            record.video = "-"
        if not hasattr(record, "step"):
            record.step = "-"
        if not hasattr(record, "status"):
            record.status = "-"
        return True


def _build_formatter() -> logging.Formatter:
    # Friendly, greppable line with key fields first.
    # Example:
    # 2025-10-11T17:22:02Z INFO pid=12345 MainThread yt.pipeline session=... video=- step=batch status=QUEUED - Batch accepted size=12
    fmt = "%(asctime)s %(levelname)s pid=%(process)d %(threadName)s %(name)s session=%(session)s video=%(video)s step=%(step)s status=%(status)s - %(message)s"
    datefmt = "%Y-%m-%dT%H:%M:%SZ"
    formatter = logging.Formatter(fmt=fmt, datefmt=datefmt)
    # Force UTC ISO time
    formatter.converter = _utc_time
    return formatter


def _utc_time(*args):  # type: ignore[override]
    import time as _time
    return _time.gmtime(*args)


def _ensure_dir() -> None:
    """
    Ensure the log directory exists. If the directory cannot be created due to
    environment constraints (e.g., disk full), record the reason and allow
    caller to gracefully fallback to console logging.
    """
    global _file_logging_enabled, _file_logging_disabled_reason
    try:
        _LOG_DIR.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        _file_logging_enabled = False
        _file_logging_disabled_reason = f"log dir init failed: {type(e).__name__}: {e}"


class DailyFolderHandler(logging.Handler):
    """
    Logging handler that writes to ``logs/{name}/{YYYY-MM-DD}.log``.

    On each :meth:`emit`, checks if the UTC date has changed and opens a new
    file for the current date.  Thread-safe.
    """

    def __init__(
        self,
        name: str,
        log_dir: Optional[Path] = None,
        encoding: str = "utf-8",
    ):
        super().__init__()
        self._log_dir = (log_dir or _LOG_DIR) / name
        self._encoding = encoding
        self._lock_rw = threading.Lock()
        self._current_date: Optional[date] = None
        self._stream = None
        self._open_today()

    # -- internal helpers --------------------------------------------------

    def _today_path(self) -> Path:
        return self._log_dir / f"{date.today().isoformat()}.log"

    def _open_today(self) -> None:
        try:
            self._log_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        today = date.today()
        if self._stream is not None and self._current_date == today:
            return
        self._close_stream()
        try:
            self._stream = open(self._today_path(), "a", encoding=self._encoding)
        except Exception:
            self._stream = None
        self._current_date = today

    def _close_stream(self) -> None:
        if self._stream:
            try:
                self._stream.flush()
                self._stream.close()
            except Exception:
                pass
            self._stream = None

    # -- public API --------------------------------------------------------

    def emit(self, record: logging.LogRecord) -> None:
        try:
            with self._lock_rw:
                if date.today() != self._current_date:
                    self._open_today()
                if self._stream is None:
                    return
                msg = self.format(record)
                self._stream.write(msg + "\n")
                self._stream.flush()
        except Exception:
            self.handleError(record)

    def close(self) -> None:
        with self._lock_rw:
            self._close_stream()
        super().close()


def make_daily_handler(
    name: str,
    formatter: Optional[logging.Formatter] = None,
    log_dir: Optional[Path] = None,
) -> DailyFolderHandler:
    """Convenience factory: creates a :class:`DailyFolderHandler` with a formatter."""
    handler = DailyFolderHandler(name, log_dir=log_dir)
    handler.setFormatter(formatter or _build_formatter())
    return handler


def _init_handlers_once() -> None:
    global _initialized
    if _initialized:
        return
    # Try to prepare file logging unless explicitly disabled
    if _file_logging_enabled:
        _ensure_dir()
    ctx_filter = _ContextFilter()

    # Create a dedicated file per pipeline stage logger name
    for key, folder_name in _FILE_MAP.items():
        logger_name = f"yt.{key}"
        logger = logging.getLogger(logger_name)
        if _file_logging_enabled:
            # Attach daily folder handler once per logger
            if not any(isinstance(h, DailyFolderHandler) for h in logger.handlers):
                try:
                    file_handler = make_daily_handler(folder_name)
                    logger.addHandler(file_handler)
                except Exception as e:
                    # Fall back to console stream if handler init fails (e.g., disk full at open time)
                    global _file_logging_disabled_reason
                    _file_logging_disabled_reason = f"file handler init failed for {folder_name}: {type(e).__name__}: {e}"
                    # Avoid repeating for next loggers in this process
                    # Do not toggle _file_logging_enabled here to preserve already-added handlers for other loggers
                    if not any(isinstance(h, StreamHandler) for h in logger.handlers):
                        sh = StreamHandler()
                        sh.setFormatter(_build_formatter())
                        logger.addHandler(sh)
        else:
            # File logging disabled: ensure a console stream exists for visibility
            if not any(isinstance(h, StreamHandler) for h in logger.handlers):
                sh = StreamHandler()
                sh.setFormatter(_build_formatter())
                logger.addHandler(sh)
        # Ensure records have context fields
        if not any(isinstance(f, _ContextFilter) for f in logger.filters):
            logger.addFilter(ctx_filter)
        # Respect global LOG_LEVEL for all; can be overridden per logger by caller if desired
        logger.setLevel(getattr(logging, _DEFAULT_LEVEL, logging.INFO))
        # db_pool stats are sampled every 30s and would spam the console; keep them in
        # logs/db_pool/{date}.log only. Other loggers still propagate to root.
        logger.propagate = (key != "db_pool")

    _initialized = True


def get_logger(name: str) -> logging.Logger:
    """
    Return a stage-specific logger bound to its own rotating file under logs/.
    Valid names: pipeline, rapid, diarization, transcription, ner
    """
    if name not in _FILE_MAP:
        raise ValueError(f"Unknown pipeline logger '{name}'. Expected one of: {', '.join(sorted(_FILE_MAP.keys()))}")
    _init_handlers_once()
    return logging.getLogger(f"yt.{name}")


def pipeline_logger() -> logging.Logger:
    return get_logger("pipeline")


def rapid_logger() -> logging.Logger:
    return get_logger("rapid")


def diarization_logger() -> logging.Logger:
    return get_logger("diarization")


def transcription_logger() -> logging.Logger:
    return get_logger("transcription")


def ner_logger() -> logging.Logger:
    return get_logger("ner")

def script_logger() -> logging.Logger:
    # Unified script generation logger targeting logs/script.log
    # Alias keys: "script" and "script_generation" both map to the same file.
    return get_logger("script")

def elevenlab_logger() -> logging.Logger:
    # Dedicated logger for ElevenLabs API I/O and audio generation steps -> logs/elevenlab.log
    return get_logger("elevenlab")


def hume_logger() -> logging.Logger:
    # Dedicated logger for Hume API I/O and audio generation steps -> logs/hume.log
    return get_logger("hume")

def channel_suggestion_logger() -> logging.Logger:
    # Dedicated logger for Channel Suggestion APIs -> logs/channel_suggestion.log
    return get_logger("channel_suggestion")

def subscribe_logger() -> logging.Logger:
    # Dedicated logger for subscribe scraping/actions -> logs/subscribe.log
    return get_logger("subscribe")

def channel_scraping_logger() -> logging.Logger:
    # Dedicated logger for channel detail scraping -> logs/channel_scraping.log
    return get_logger("channel_scraping")

def ai_pis_logger() -> logging.Logger:
    # Dedicated logger for AI PIS LLM I/O -> logs/ai_pis.log
    return get_logger("ai_pis")

def x_main_logger() -> logging.Logger:
    # Dedicated logger for X main pipeline job -> logs/x_main.log
    return get_logger("x_main")

def x_growth_logger() -> logging.Logger:
    # Dedicated logger for X growth check job -> logs/x_growth.log
    return get_logger("x_growth")

def x_reddit_logger() -> logging.Logger:
    # Dedicated logger for Reddit scheduler job -> logs/x_reddit.log
    return get_logger("x_reddit")


def db_pool_logger() -> logging.Logger:
    # Dedicated logger for DB connection-pool stats sampler -> logs/db_pool/{date}.log
    return get_logger("db_pool")


def log_step(
    logger: logging.Logger,
    *,
    session_id: Optional[str] = None,
    video_id: Optional[str] = None,
    step: Optional[str] = None,
    status: Optional[str] = None,
    message: Optional[str] = None,
    level: str = "INFO",
    **fields: Any,
) -> None:
    """
    Convenience helper to log a structured pipeline event consistently.

    The log line places key context up-front and appends a JSON payload to message for machine-friendly parsing.
    """
    extra = {
        "session": session_id or "-",
        "video": video_id or "-",
        "step": step or "-",
        "status": status or "-",
    }
    payload = {}
    if fields:
        payload.update(fields)

    msg_tail = f" {json.dumps(payload, ensure_ascii=False)}" if payload else ""
    text = (message or "").strip()
    if not text:
        text = "event"

    lvl = getattr(logging, (level or "INFO").upper(), logging.INFO)
    logger.log(lvl, f"{text}{msg_tail}", extra=extra)
