"""Shared, ban-free SRT fetcher.

Centralizes the caption-fetch pipeline so the SRT-backfill cron AND all the
inline collectors (NEW_TO_YOU, HOME, AI_PIS_SEARCH, transcribe_api) use the
same code path. This is what replaces every direct call to yt-dlp's
``download_subtitle_for_video()`` so we stop racking up HTTP 429s.

Three tiers, evaluated in order:

1. **RapidAPI ``/get_transcript``** (proxied via their IP fleet)
   - Cost: 2 units/call
   - Coverage: ~22% of candidates today (public-caption videos)
   - Ban risk: zero (their IPs absorb rate limits)

2. **``youtube-transcript-api`` (anonymous)**
   - Cost: free
   - Coverage: small marginal lift over tier 1 (different parsing path
     sometimes catches cache-staleness cases)
   - Ban risk: our IP; rare 429s under normal load
   - Mechanism: fetches the YouTube watch page directly, extracts
     ``ytInitialPlayerResponse.captions.playerCaptionsTracklistRenderer``,
     calls the ``timedtext`` URL. Same as raw curl but maintained.

3. **``youtube-transcript-api`` + cookies** (authenticated, ``youtube_cookies.txt``)
   - Cost: free
   - Coverage: the "YouTube hides captions from anon scrapers" bucket
     (Anthropic keynotes, Datadog/Claude talks etc.). YouTube returns
     much more caption metadata to authenticated requests.
   - Ban risk: our IP; same 429 budget as tier 2

Returns a ``(path, reason, extras)`` triple:
- success: ``(srt_path, None, {"source": "cache|rapidapi|transcript_api|transcript_api_cookies"})``
- failure: ``(None, reason, {...})``

Failure reasons (used in observability counters):
- ``rapidapi_no_key``        no RAPID_API_KEY configured + tiers 2/3 also empty
- ``rapidapi_returned_empty`` RapidAPI ran (200/429/4xx/empty) + tiers 2/3 empty
- ``rapidapi_exception``     RapidAPI raised + tiers 2/3 empty
- ``transcript_api_no_track`` tier 2 succeeded reaching YouTube but no
                               captions; tier 3 also empty
- ``transcript_api_cookies_no_track`` tier 3 also empty (cookies didn't help)
- ``no_caption_track``       umbrella when all tiers report no captions
- ``transcript_api_exception`` library raised in tiers 2/3
- ``unknown``                catch-all

Used by:
- src/jobs/srt_backfill_cron.py
- src/agents/video_selection_agent.py (NEW_TO_YOU collector)
- src/agents/home_recommendation_selection_agent.py (HOME collector)
- src/ai_pis/module_9_3_external.py (AI_PIS_SEARCH M3)
- src/transcribe_api.py (sync transcribe endpoint)
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger("yt.srt_fetcher")


def _out_dir() -> Path:
    try:
        from src.settings_provider import get_setting_value  # type: ignore
        d = Path(get_setting_value("AUDIO_DOWNLOAD_DIR", "downloads") or "downloads")
    except Exception:
        d = Path(os.getenv("AUDIO_DOWNLOAD_DIR", "downloads"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _bool_setting(key: str, default: bool) -> bool:
    try:
        from src.settings_provider import get_setting_value  # type: ignore
        raw = get_setting_value(key, None)
    except Exception:
        raw = None
    if raw is None:
        raw = os.getenv(key)
    if raw is None:
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _int_setting(key: str, default: int) -> int:
    try:
        from src.settings_provider import get_setting_value  # type: ignore
        raw = get_setting_value(key, None)
    except Exception:
        raw = None
    if raw is None:
        raw = os.getenv(key)
    try:
        return int(str(raw).strip()) if raw is not None and str(raw).strip() != "" else default
    except Exception:
        return default


# ── Cache + S3 short-circuits ─────────────────────────────────────────────────

def _cache_hit(video_id: str) -> Optional[str]:
    """Reuse a previously-fetched SRT on disk (saves quota + time)."""
    if not _bool_setting("SRT_USE_CACHE", True):
        return None
    try:
        min_bytes = _int_setting("SRT_MIN_BYTES", 200)
        existing = _out_dir() / f"{video_id}.srt"
        if existing.is_file() and existing.stat().st_size >= min_bytes:
            return str(existing)
    except Exception:
        pass
    return None


def _s3_hit(video_id: str) -> Optional[str]:
    """Rehydrate from S3 if srt_backup_cron uploaded yesterday's SRT there."""
    try:
        from src.services.srt_storage import fetch_srt_from_s3  # type: ignore
        return fetch_srt_from_s3(video_id, _out_dir())
    except Exception:
        return None


# ── Tier 1: RapidAPI /get_transcript ──────────────────────────────────────────

def _try_rapidapi(video_id: str, lang: str = "en") -> Tuple[Optional[str], str]:
    """Returns (path_or_None, status). status in {ok, no_key, returned_none, exception}."""
    # Check for API key first to avoid wasted import.
    try:
        from src.settings_provider import get_secret as _get_secret  # type: ignore
        rapid_key = (_get_secret("RAPID_API_KEY") or _get_secret("RAPIDAPI_KEY")
                     or os.getenv("RAPID_API_KEY") or os.getenv("RAPIDAPI_KEY") or "").strip()
    except Exception:
        rapid_key = (os.getenv("RAPID_API_KEY") or os.getenv("RAPIDAPI_KEY") or "").strip()
    if not rapid_key:
        return None, "no_key"

    try:
        from src.ai_pis.module_9_3_external import _fetch_transcript_rapidapi  # type: ignore
        path = _fetch_transcript_rapidapi(video_id, lang=lang)
        if path and Path(path).is_file() and Path(path).stat().st_size > 0:
            return path, "ok"
        return None, "returned_none"
    except Exception as e:
        logger.debug("srt_fetcher: rapidapi tier failed for %s: %s", video_id, e, exc_info=True)
        return None, "exception"


# ── Tiers 2 + 3: youtube-transcript-api ───────────────────────────────────────

def _try_transcript_api(video_id: str, *, use_cookies: bool, langs: Optional[list[str]] = None
                        ) -> Tuple[Optional[str], str]:
    """Returns (path_or_None, status). status in {ok, no_track, exception}."""
    try:
        from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore
    except Exception:
        logger.debug("srt_fetcher: youtube-transcript-api not installed")
        return None, "exception"

    langs = langs or ["en"]

    # Cookie-authenticated path uses a requests.Session with cookies loaded.
    http_client = None
    if use_cookies:
        cookie_path = os.getenv("YOUTUBE_COOKIES_PATH", "youtube_cookies.txt")
        if not Path(cookie_path).is_file():
            return None, "exception"
        try:
            import http.cookiejar as cookielib
            import requests  # type: ignore
            jar = cookielib.MozillaCookieJar(cookie_path)
            jar.load(ignore_discard=True, ignore_expires=True)
            http_client = requests.Session()
            http_client.cookies = jar  # type: ignore[assignment]
        except Exception as e:
            logger.debug("srt_fetcher: failed to load cookies for %s: %s", video_id, e)
            return None, "exception"

    try:
        yta = YouTubeTranscriptApi(http_client=http_client) if http_client else YouTubeTranscriptApi()
        result = yta.fetch(video_id, languages=tuple(langs))
        snippets = list(result)
        if not snippets:
            return None, "no_track"
        # Convert FetchedTranscriptSnippet → SRT format
        srt_text = _snippets_to_srt(snippets)
        if not srt_text or len(srt_text) < 50:
            return None, "no_track"
        out = _out_dir() / f"{video_id}.srt"
        out.write_text(srt_text, encoding="utf-8")
        if out.stat().st_size < _int_setting("SRT_MIN_BYTES", 200):
            return None, "no_track"
        return str(out), "ok"
    except Exception as e:
        msg = str(e).lower()
        # Common case: video has no captions in the requested language.
        # The lib raises TranscriptsDisabled, NoTranscriptFound, etc.
        if "no transcript" in msg or "transcripts disabled" in msg \
                or "youtubedataapi" in msg or "could not retrieve" in msg \
                or "no element" in msg:
            return None, "no_track"
        logger.debug("srt_fetcher: transcript_api(%s, cookies=%s) failed for %s: %s",
                     langs, use_cookies, video_id, e, exc_info=True)
        return None, "exception"


def _snippets_to_srt(snippets) -> str:
    """Convert FetchedTranscriptSnippet list → SRT-format text."""
    def fmt(t: float) -> str:
        h = int(t // 3600)
        m = int((t % 3600) // 60)
        s = int(t % 60)
        ms = int((t - int(t)) * 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    lines = []
    for i, sn in enumerate(snippets, start=1):
        text = (getattr(sn, "text", "") or "").strip()
        if not text:
            continue
        start = float(getattr(sn, "start", 0.0))
        dur = float(getattr(sn, "duration", 0.0))
        lines.append(str(i))
        lines.append(f"{fmt(start)} --> {fmt(start + dur)}")
        lines.append(text)
        lines.append("")
    return "\n".join(lines)


# ── Public API ────────────────────────────────────────────────────────────────

def fetch_srt(video_id: str, *, lang: str = "en") -> Tuple[Optional[str], Optional[str], Dict[str, Any]]:
    """Try cache → S3 → RapidAPI → transcript-api (anon) → transcript-api (cookies).

    See module docstring for return semantics and reason vocabulary.
    """
    extras: Dict[str, Any] = {}
    if not video_id:
        return None, "unknown", extras

    # Cache + S3 short-circuits
    cached = _cache_hit(video_id)
    if cached:
        return cached, None, {"source": "cache"}
    s3 = _s3_hit(video_id)
    if s3:
        return s3, None, {"source": "s3"}

    # Tier 1: RapidAPI /get_transcript
    path, rapidapi_status = _try_rapidapi(video_id, lang=lang)
    extras["rapidapi"] = rapidapi_status
    if path:
        return path, None, {"source": "rapidapi", **extras}

    # LANE RULE (ours, anooj 2026-12-11, Phase 4 started on captions only):
    # tiers 2 and 3 fetch YouTube's watch page and caption URLs directly, tier 3
    # with a signed-in account's cookies. Both are held until anooj decides on
    # them; SRT_DIRECT_YOUTUBE (settings table, then env) must be true to try
    # them. Held is recorded as "held", not as a failure, and the reason below
    # then comes from the RapidAPI tier.
    if not _bool_setting("SRT_DIRECT_YOUTUBE", False):
        extras["transcript_api"] = "held"
        extras["transcript_api_cookies"] = "held"
        if rapidapi_status == "no_key":
            return None, "rapidapi_no_key", extras
        if rapidapi_status == "exception":
            return None, "rapidapi_exception", extras
        if rapidapi_status == "returned_none":
            return None, "rapidapi_returned_empty", extras
        return None, "unknown", extras

    # Tier 2: youtube-transcript-api anonymous
    path, ta_anon_status = _try_transcript_api(video_id, use_cookies=False, langs=[lang])
    extras["transcript_api"] = ta_anon_status
    if path:
        return path, None, {"source": "transcript_api", **extras}

    # Tier 3: youtube-transcript-api with cookies
    if _bool_setting("SRT_FETCHER_USE_COOKIES", True):
        path, ta_ck_status = _try_transcript_api(video_id, use_cookies=True, langs=[lang])
        extras["transcript_api_cookies"] = ta_ck_status
        if path:
            return path, None, {"source": "transcript_api_cookies", **extras}
    else:
        ta_ck_status = "skipped"
        extras["transcript_api_cookies"] = ta_ck_status

    # Reason composition — favour the deepest signal we got.
    if ta_ck_status == "no_track" or (ta_ck_status == "skipped" and ta_anon_status == "no_track"):
        reason = "no_caption_track"
    elif ta_anon_status == "no_track":
        reason = "transcript_api_no_track"
    elif ta_anon_status == "exception" and ta_ck_status == "exception":
        reason = "transcript_api_exception"
    elif rapidapi_status == "no_key":
        reason = "rapidapi_no_key"
    elif rapidapi_status == "exception":
        reason = "rapidapi_exception"
    elif rapidapi_status == "returned_none":
        reason = "rapidapi_returned_empty"
    else:
        reason = "unknown"

    return None, reason, extras


__all__ = ["fetch_srt"]
