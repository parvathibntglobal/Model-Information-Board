"""
AI PIS — Module 9.3 External: External YouTube Search (M3)
============================================================
Searches YouTube via RapidAPI when internal DB lacks sufficient topics
for a given AI PIS query. Discovered videos are queued for the full
transcription pipeline (audio → Whisper → diarization → topic generation).

Additionally downloads SRT subtitles for discovered videos and generates
topics from the SRT text (transcript_source='srt') so that the current
query can use them immediately. The daily transcription cron will later
replace these SRT-based topics with higher-quality Whisper-based ones.

Public interface:
  search_and_queue_external_videos(keyword_sets, query_id) → dict
      Searches YouTube, upserts video+channel rows, marks them SELECTED,
      downloads SRT, generates topics from SRT, returns external topics.

  compute_topic_threshold(keyword_sets, query_dimensions) → int
      Calculates the minimum number of internal topics needed before
      external search is skipped. NOT hardcoded — based on keyword set
      coverage and query complexity.
"""
from __future__ import annotations

import json
import logging
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

logger = logging.getLogger("ai_pis.module_9_3_external")

try:
    from src.settings_provider import get_secret, get_setting_value
except Exception:
    get_secret = lambda key, default=None: os.getenv(key, default)  # type: ignore
    get_setting_value = lambda key, default=None: os.getenv(key, default)  # type: ignore

try:
    from src.pipeline_logger import ai_pis_logger
    _ext_logger = ai_pis_logger()
except Exception:
    _ext_logger = logging.getLogger("yt.ai_pis")

try:
    from src.llm_usage_tracker import track_llm_usage, extract_usage
except Exception:
    track_llm_usage = lambda **kwargs: None
    extract_usage = lambda resp_json: {}

from src.ai_pis._http import sync_client as _http_client

_DEFAULT_MODEL = "google/gemini-2.5-flash"
_SRT_MAX_CHARS = 12000  # truncate SRT text sent to LLM to keep prompt within limits


# ---------------------------------------------------------------------------
# DB helper
# ---------------------------------------------------------------------------

def _get_conn():
    from src.db_pool import _get_bg_pool
    return _get_bg_pool().getconn()


# ---------------------------------------------------------------------------
# Threshold calculation — NOT hardcoded
# ---------------------------------------------------------------------------

def compute_topic_threshold(
    keyword_sets: Dict[str, List[str]],
    query_dimensions: Dict[str, Any],
) -> int:
    """
    Calculate the minimum number of internal topics required before we
    skip external YouTube search.

    Factors:
      - Number of active keyword sets (more sets = higher bar)
      - Number of entities in the query (more entities = needs more coverage)
      - Number of research dimensions (broader query = needs more data)
      - Base minimum from settings (AI_PIS_EXTERNAL_SEARCH_MIN_TOPICS)

    Returns:
        int: minimum topic count threshold (typically 3–15)
    """
    # Base minimum — configurable via settings
    try:
        base = int(get_setting_value("AI_PIS_EXTERNAL_SEARCH_MIN_TOPICS") or "3")
    except (TypeError, ValueError):
        base = 3

    # Count non-empty keyword sets
    active_sets = sum(1 for k, v in keyword_sets.items() if v)
    # More keyword sets = query covers more angles = needs more topics
    set_factor = min(active_sets, 6)  # cap at 6 (sets A-L)

    # Entity count factor
    entities = query_dimensions.get("entities") or []
    entity_factor = min(len(entities), 4)  # cap contribution at 4

    # Research dimensions factor
    dimensions = query_dimensions.get("research_dimensions") or []
    dim_factor = min(len(dimensions), 3)  # cap at 3

    threshold = base + set_factor + entity_factor + dim_factor

    # Clamp between 3 and 20
    threshold = max(3, min(threshold, 20))

    logger.info(
        "module_9_3_external: threshold=%d (base=%d sets=%d entities=%d dims=%d)",
        threshold, base, set_factor, entity_factor, dim_factor,
    )
    return threshold


# ---------------------------------------------------------------------------
# External YouTube search + queue for transcription
# ---------------------------------------------------------------------------

def search_and_queue_external_videos(
    keyword_sets: Dict[str, List[str]],
    query_id: str = "-",
    *,
    max_videos_per_term: int = 5,
    max_total_videos: int = 15,
) -> Dict[str, Any]:
    """
    Search YouTube via RapidAPI for videos matching keyword sets,
    then insert them into the DB as SELECTED so the transcription
    cron picks them up for full processing.

    Args:
        keyword_sets:       Dict of keyword sets (A, B, C, G, H are high-priority).
        query_id:           For logging traceability.
        max_videos_per_term: Max videos to keep per search term.
        max_total_videos:   Cap on total new videos queued.

    Returns:
        Dict with keys: ok, queued_count, video_ids, errors
    """
    result: Dict[str, Any] = {
        "ok": False,
        "queued_count": 0,
        "video_ids": [],
        "skipped_existing": 0,
        "external_topics": [],
        "errors": [],
    }

    # Check external search mode: off / auto / always (default: auto)
    # "off"    → never run external search
    # "auto"   → only when called (threshold-based from orchestrator)
    # "always" → always run (orchestrator bypasses threshold check)
    # Legacy AI_PIS_EXTERNAL_SEARCH_ENABLED=false is treated as mode=off
    try:
        mode = (
            get_setting_value("AI_PIS_EXTERNAL_SEARCH_MODE")
            or os.getenv("AI_PIS_EXTERNAL_SEARCH_MODE", "")
        ).strip().lower()
        if not mode:
            # Fall back to legacy enabled flag
            enabled = get_setting_value("AI_PIS_EXTERNAL_SEARCH_ENABLED") or os.getenv(
                "AI_PIS_EXTERNAL_SEARCH_ENABLED", "true"
            )
            if str(enabled).strip().lower() in ("false", "0", "no", "off"):
                mode = "off"
            else:
                mode = "auto"
        if mode == "off":
            logger.info("module_9_3_external: external search disabled (mode=off)")
            result["ok"] = True
            result["errors"].append("external_search_disabled")
            return result
    except Exception:
        pass

    # Flatten high-priority keyword sets into search terms
    search_terms: List[str] = []
    for set_key in ("A", "B", "C", "G", "H"):
        for term in (keyword_sets.get(set_key) or [])[:3]:
            if term and term.strip():
                search_terms.append(term.strip())

    if not search_terms:
        logger.warning("module_9_3_external: no search terms from keyword sets")
        result["ok"] = True
        return result

    # Deduplicate search terms (case-insensitive)
    seen_terms: Set[str] = set()
    unique_terms: List[str] = []
    for t in search_terms:
        key = t.lower()
        if key not in seen_terms:
            seen_terms.add(key)
            unique_terms.append(t)
    search_terms = unique_terms[:10]  # cap at 10 terms

    _ext_logger.info(
        "EXTERNAL_SEARCH_START | query_id=%s | terms=%d",
        query_id, len(search_terms),
    )

    # Lazy imports
    try:
        from src.services.rapidapi_search_client import RapidAPISearchClient
    except Exception as exc:
        logger.error("module_9_3_external: cannot import RapidAPISearchClient: %s", exc)
        result["errors"].append(f"import_error: {exc}")
        return result

    try:
        from src.storage import PostgresStorage
    except Exception as exc:
        logger.error("module_9_3_external: cannot import PostgresStorage: %s", exc)
        result["errors"].append(f"import_error: {exc}")
        return result

    dsn = os.getenv("POSTGRES_URL")
    if not dsn:
        result["errors"].append("POSTGRES_URL not configured")
        return result

    client = RapidAPISearchClient()
    storage = PostgresStorage(dsn)

    # Collect all candidate videos from search
    candidates: List[Dict[str, Any]] = []

    for term in search_terms:
        try:
            res = client.search(term)
            if not res.get("ok") or not isinstance(res.get("data"), dict):
                err = res.get("error", "unknown")
                logger.warning("module_9_3_external: search failed for term='%s': %s", term, err)
                result["errors"].append(f"search_failed:{term}:{err}")
                continue

            # Extract video items from RapidAPI response
            data_items = res["data"].get("data") or []
            if not isinstance(data_items, list):
                continue

            for item in data_items:
                if not isinstance(item, dict):
                    continue
                if (item.get("type") or "").lower() != "video":
                    continue

                video_id = (item.get("videoId") or "").strip()
                title = (item.get("title") or "").strip()
                if not video_id or not title:
                    continue

                candidates.append({
                    "video_id": video_id,
                    "title": title,
                    "description": (item.get("description") or "").strip(),
                    "channel_id": (item.get("channelId") or "").strip(),
                    "channel_title": (item.get("channelTitle") or "").strip(),
                    "length_text": (item.get("lengthText") or "").strip(),
                    "thumbnail": _first_thumb_url(item.get("thumbnail")),
                    "search_term": term,
                })

        except Exception as exc:
            logger.warning("module_9_3_external: error searching term='%s': %s", term, exc)
            result["errors"].append(f"exception:{term}:{exc}")

    if not candidates:
        logger.info("module_9_3_external: no candidates found from %d terms", len(search_terms))
        result["ok"] = True
        return result

    # Deduplicate candidates by video_id
    seen_ids: Set[str] = set()
    unique_candidates: List[Dict[str, Any]] = []
    for c in candidates:
        vid = c["video_id"]
        if vid not in seen_ids:
            seen_ids.add(vid)
            unique_candidates.append(c)
    candidates = unique_candidates[:max_total_videos * 2]  # keep extra for filtering

    # Check which videos already exist in DB
    candidate_ids = [c["video_id"] for c in candidates]
    try:
        existing_ids = set(storage.get_existing_video_ids(candidate_ids) or [])
    except Exception:
        existing_ids = set()

    result["skipped_existing"] = len(existing_ids & set(candidate_ids))

    # Filter to new videos only
    new_candidates = [c for c in candidates if c["video_id"] not in existing_ids][:max_total_videos]

    if not new_candidates:
        logger.info(
            "module_9_3_external: all %d candidates already in DB", len(candidates),
        )
        result["ok"] = True
        return result

    # Insert new channels + videos into DB
    queued_ids: List[str] = []

    for c in new_candidates:
        try:
            channel_id = c["channel_id"] or f"unknown_{c['video_id']}"
            channel_title = c["channel_title"] or "Unknown"

            # Upsert channel
            storage.upsert_channel(
                yt_channel_id=channel_id,
                name=channel_title,
                canonical_url=f"https://www.youtube.com/channel/{channel_id}" if c["channel_id"] else None,
                handle=None,
                subscriber_text=None,
                is_subscribed=None,
                thumbnail_url=None,
                description=None,
            )

            # Upsert video with status SELECTED so transcription cron picks it up
            watch_url = f"https://www.youtube.com/watch?v={c['video_id']}"
            duration_sec = _parse_length_text(c.get("length_text"))

            storage.upsert_videos(videos=[{
                "yt_video_id": c["video_id"],
                "yt_channel_id": channel_id,
                "title": c["title"],
                "watch_url": watch_url,
                "description": c["description"] or None,
                "thumbnail_url": c["thumbnail"],
                "duration_sec": duration_sec,
                "view_count": None,
                "category": None,
                "published_at": None,
                "feed_type": "AI_PIS_SEARCH",
                "raw_payload": {
                    "source": "ai_pis_external_search",
                    "query_id": query_id,
                    "search_term": c["search_term"],
                },
            }])

            # Mark as SELECTED for transcription
            storage.update_video_statuses([
                (c["video_id"], "SELECTED", "ai_pis_external_search"),
            ])

            queued_ids.append(c["video_id"])

        except Exception as exc:
            logger.warning(
                "module_9_3_external: failed to queue video %s: %s",
                c["video_id"], exc,
            )
            result["errors"].append(f"queue_failed:{c['video_id']}:{exc}")

    result["ok"] = True
    result["queued_count"] = len(queued_ids)
    result["video_ids"] = queued_ids

    # -----------------------------------------------------------------
    # SRT download + topic generation for current query use
    # -----------------------------------------------------------------
    # Build list of candidates eligible for SRT topic generation:
    #   1. Newly queued videos (just inserted above)
    #   2. Existing videos that have no topics yet
    srt_candidates: List[Dict[str, Any]] = []

    # 1. New candidates that were successfully queued
    queued_set = set(queued_ids)
    for c in new_candidates:
        if c["video_id"] in queued_set:
            srt_candidates.append(c)

    # 2. Existing videos without topics — build candidate dicts from original search
    existing_candidate_ids = list(existing_ids & set(candidate_ids))
    if existing_candidate_ids:
        no_topic_ids = set(_find_existing_videos_without_topics(existing_candidate_ids))
        if no_topic_ids:
            # Build candidate dicts for these from the original search results
            candidate_map = {c["video_id"]: c for c in candidates}
            for vid in no_topic_ids:
                if vid in candidate_map:
                    srt_candidates.append(candidate_map[vid])
            logger.info(
                "module_9_3_external: %d existing videos without topics added for SRT processing | query_id=%s",
                len(no_topic_ids), query_id,
            )

    # Run parallel SRT download + topic generation
    if srt_candidates:
        external_topics = _process_videos_srt_topics(
            srt_candidates,
            query_id=query_id,
            max_workers=min(5, len(srt_candidates)),
        )
        result["external_topics"] = external_topics

    _ext_logger.info(
        "EXTERNAL_SEARCH_DONE | query_id=%s | searched=%d terms | "
        "candidates=%d | existing=%d | queued=%d | srt_topics=%d | errors=%d",
        query_id, len(search_terms), len(candidates),
        result["skipped_existing"], len(queued_ids),
        len(result.get("external_topics", [])), len(result["errors"]),
    )

    logger.info(
        "module_9_3_external: queued %d new videos, generated %d SRT topics (query_id=%s)",
        len(queued_ids), len(result.get("external_topics", [])), query_id,
    )
    return result


# ---------------------------------------------------------------------------
# Prompt loader
# ---------------------------------------------------------------------------

_PROMPTS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "prompts"))


def _load_prompt_file(filename: str) -> str:
    path = os.path.join(_PROMPTS_DIR, filename)
    if not os.path.exists(path):
        raise FileNotFoundError(f"Prompt file not found at {path}")
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------------------
# LLM helper
# ---------------------------------------------------------------------------

def _call_llm(
    prompt: str,
    max_tokens: int = 2000,
    *,
    step_label: str = "unknown",
    query_id: str = "-",
) -> Optional[str]:
    api_key = get_secret("OPENROUTER_API_KEY") or os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        logger.warning("module_9_3_external: OPENROUTER_API_KEY not set")
        return None
    model = get_setting_value("OPENROUTER_MODEL") or os.getenv("OPENROUTER_MODEL", _DEFAULT_MODEL)
    try:
        payload: Dict[str, Any] = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
            "temperature": 0.3,
        }
        _ext_logger.info(
            "LLM_REQUEST | step=%s | query_id=%s | model=%s | prompt_length=%d",
            step_label, query_id, model, len(prompt),
        )
        import time as _time
        t0 = _time.time()
        resp = _http_client.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
        )
        elapsed_ms = int((_time.time() - t0) * 1000)
        if resp.status_code != 200:
            logger.warning("module_9_3_external: LLM HTTP %d for %s", resp.status_code, step_label)
            track_llm_usage(module="module_9_3_external", step_label=step_label, model=model,
                            query_id=query_id, http_status=resp.status_code, latency_ms=elapsed_ms,
                            error=f"HTTP {resp.status_code}")
            return None
        resp_json = resp.json()
        track_llm_usage(module="module_9_3_external", step_label=step_label, model=model,
                        query_id=query_id, http_status=resp.status_code, latency_ms=elapsed_ms,
                        **extract_usage(resp_json))
        content = (resp_json.get("choices", [{}])[0].get("message") or {}).get("content") or ""
        _ext_logger.info(
            "LLM_RESPONSE | step=%s | query_id=%s | response_length=%d",
            step_label, query_id, len(content),
        )
        return content
    except Exception as exc:
        logger.warning("module_9_3_external: LLM call failed for %s: %s", step_label, exc)
        return None


# ---------------------------------------------------------------------------
# SRT download helper (parallel-safe, per-video)
# ---------------------------------------------------------------------------

def _download_srt_for_video(video_id: str, *, throttle: str = "interactive") -> Optional[str]:
    """Download SRT for a video, return path or None.

    ``throttle`` selects the global rate-limit bucket: "interactive" for live
    M3 user-query path (default — M3 is on the request thread) and "batch"
    for cron-driven callers like the backfill job.
    """
    out_dir = Path(get_setting_value("AUDIO_DOWNLOAD_DIR", "downloads") or "downloads")
    out_dir.mkdir(parents=True, exist_ok=True)

    # Cache short-circuit — same gate as download_subtitle_for_video, but we
    # check here too so M3 doesn't need to import that helper just for the
    # disk lookup.
    try:
        if (get_setting_value("SRT_USE_CACHE", "true") or "true").strip().lower() in {"1", "true", "yes", "on"}:
            min_bytes = 200
            try:
                min_bytes = int(get_setting_value("SRT_MIN_BYTES", "200") or 200)
            except Exception:
                min_bytes = 200
            existing = out_dir / f"{video_id}.srt"
            if existing.is_file() and existing.stat().st_size >= min_bytes:
                return str(existing)
    except Exception:
        pass

    # S3 fallback before any network egress. If yesterday's SRT was uploaded
    # by srt_backup_cron and the local copy was deleted, rehydrate now.
    try:
        from src.services.srt_storage import fetch_srt_from_s3
        s3_path = fetch_srt_from_s3(video_id, out_dir)
        if s3_path:
            return s3_path
    except Exception:
        pass

    try:
        from src.agents.video_selection_agent import download_subtitle_for_video
    except Exception as exc:
        logger.warning("module_9_3_external: cannot import download_subtitle_for_video: %s", exc)
        return None

    try:
        srt_path = download_subtitle_for_video(video_id, out_dir=out_dir, throttle=throttle)
        if srt_path and os.path.isfile(srt_path) and os.path.getsize(srt_path) > 0:
            return str(srt_path)
    except Exception as exc:
        logger.warning("module_9_3_external: SRT download failed for %s: %s", video_id, exc)
    return None


def _ms_to_srt_time(ms: int) -> str:
    """Convert milliseconds to SRT timestamp format: HH:MM:SS,mmm"""
    if ms < 0:
        ms = 0
    hours = ms // 3_600_000
    ms %= 3_600_000
    minutes = ms // 60_000
    ms %= 60_000
    seconds = ms // 1_000
    millis = ms % 1_000
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def _fetch_transcript_rapidapi(video_id: str, lang: str = "en") -> Optional[str]:
    """
    Fetch transcript via RapidAPI yt-api.p.rapidapi.com /get_transcript endpoint.
    Converts the response to SRT format, saves as downloads/VIDEO_ID.srt, and returns the file path.

    M3 prefers this over yt-dlp because RapidAPI hides our egress IP behind their
    fleet, eliminating the YouTube rate-limit / soft-ban surface for our infra.
    """
    import requests

    out_dir = Path(get_setting_value("AUDIO_DOWNLOAD_DIR", "downloads") or "downloads")
    out_dir.mkdir(parents=True, exist_ok=True)

    # Cache short-circuit (same gate as the yt-dlp path).
    try:
        if (get_setting_value("SRT_USE_CACHE", "true") or "true").strip().lower() in {"1", "true", "yes", "on"}:
            min_bytes = 200
            try:
                min_bytes = int(get_setting_value("SRT_MIN_BYTES", "200") or 200)
            except Exception:
                min_bytes = 200
            existing = out_dir / f"{video_id}.srt"
            if existing.is_file() and existing.stat().st_size >= min_bytes:
                return str(existing)
    except Exception:
        pass

    # S3 fallback before paying RapidAPI quota. If yesterday's SRT was already
    # produced by some path and uploaded by srt_backup_cron, just rehydrate.
    try:
        from src.services.srt_storage import fetch_srt_from_s3
        s3_path = fetch_srt_from_s3(video_id, out_dir)
        if s3_path:
            return s3_path
    except Exception:
        pass

    api_key = (get_secret("RAPID_API_KEY") or get_secret("RAPIDAPI_KEY")
               or os.getenv("RAPID_API_KEY") or os.getenv("RAPIDAPI_KEY") or "").strip()
    if not api_key:
        logger.warning("module_9_3_external: no RapidAPI key for transcript fallback")
        return None

    host = (os.getenv("RAPIDAPI_HOST") or "yt-api.p.rapidapi.com").strip()
    url = f"https://{host}/get_transcript"
    headers = {
        "X-RapidAPI-Key": api_key,
        "X-RapidAPI-Host": host,
    }
    params: Dict[str, str] = {"id": video_id}
    if lang:
        params["lang"] = lang

    try:
        resp = requests.get(url, headers=headers, params=params, timeout=30)
        # 429 from RapidAPI means quota / rate-limit on their side — short
        # backoff then bail (caller will fall through to yt-dlp).
        if resp.status_code == 429:
            logger.warning("module_9_3_external: RapidAPI transcript %s returned 429 (rate limited)", video_id)
            try:
                time.sleep(min(5.0, 1.0 + random.uniform(0.0, 2.0)))
            except Exception:
                pass
            return None
        if resp.status_code != 200:
            logger.warning(
                "module_9_3_external: RapidAPI transcript %s returned %d",
                video_id, resp.status_code,
            )
            return None

        data = resp.json()
        # /get_transcript returns {"transcript": [{text, startMs, endMs}, ...]}
        segments = data.get("transcript") or []
        if not segments:
            logger.info("module_9_3_external: RapidAPI transcript %s returned empty content", video_id)
            return None

        # Build SRT content from segments
        srt_lines: List[str] = []
        seq = 0
        for seg in segments:
            text = (seg.get("text") or "").strip()
            if not text:
                continue
            seq += 1
            start_ms = int(seg.get("startMs") or 0)
            end_ms = int(seg.get("endMs") or start_ms)
            start = _ms_to_srt_time(start_ms)
            end = _ms_to_srt_time(end_ms)
            srt_lines.append(f"{seq}")
            srt_lines.append(f"{start} --> {end}")
            srt_lines.append(text)
            srt_lines.append("")

        if seq == 0:
            logger.info("module_9_3_external: RapidAPI transcript %s had no text segments", video_id)
            return None

        srt_content = "\n".join(srt_lines)
        if len(srt_content.strip()) < 50:
            logger.info("module_9_3_external: RapidAPI transcript %s too short", video_id)
            return None

        # Save as SRT file
        out_dir = Path(get_setting_value("AUDIO_DOWNLOAD_DIR", "downloads") or "downloads")
        out_dir.mkdir(parents=True, exist_ok=True)
        srt_path = out_dir / f"{video_id}.srt"
        srt_path.write_text(srt_content, encoding="utf-8")

        logger.info(
            "module_9_3_external: RapidAPI transcript saved as SRT for %s (%d segments, path=%s)",
            video_id, seq, srt_path,
        )
        return str(srt_path)

    except Exception as exc:
        logger.warning("module_9_3_external: RapidAPI transcript failed for %s: %s", video_id, exc)
        return None


def _read_srt_text(srt_path: str) -> str:
    """Read SRT file and return cleaned text (strip timestamps/numbers)."""
    import re
    try:
        with open(srt_path, "r", encoding="utf-8") as f:
            raw = f.read()
    except Exception:
        return ""
    # Remove SRT formatting: sequence numbers, timestamps, blank lines
    lines = raw.splitlines()
    text_lines: List[str] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        # Skip sequence numbers (pure digits)
        if line.isdigit():
            continue
        # Skip timestamp lines like "00:00:01,000 --> 00:00:05,000"
        if re.match(r"\d{2}:\d{2}:\d{2}[,\.]\d{3}\s*-->\s*\d{2}:\d{2}:\d{2}[,\.]\d{3}", line):
            continue
        text_lines.append(line)
    return " ".join(text_lines)


# ---------------------------------------------------------------------------
# SRT → Topic generation via LLM
# ---------------------------------------------------------------------------

def _generate_topics_from_srt(
    video_id: str,
    video_title: str,
    channel_name: str,
    srt_text: str,
    *,
    query_id: str = "-",
) -> List[Dict[str, Any]]:
    """
    Generate topics from SRT text using a single LLM call.
    Returns list of topic dicts: [{title, summary, detailed_summary, key_insights}, ...]
    """
    if not srt_text or len(srt_text.strip()) < 50:
        logger.info("module_9_3_external: SRT text too short for %s, skipping topic gen", video_id)
        return []

    # Truncate to keep within LLM context
    truncated = srt_text[:_SRT_MAX_CHARS]

    try:
        template = _load_prompt_file("ai_pis_srt_topic_generation_prompt.txt")
    except FileNotFoundError:
        logger.error("module_9_3_external: ai_pis_srt_topic_generation_prompt.txt not found")
        return []

    # Inject active category names into the prompt template
    try:
        from src.category_classifier import fetch_active_categories
        _cats = fetch_active_categories()
        _cat_names = ", ".join(c["name"] for c in _cats) if _cats else "General"
    except Exception:
        _cat_names = "General"

    prompt = template.format(
        video_id=video_id,
        video_title=video_title,
        channel_name=channel_name,
        srt_text=truncated,
        category_names=_cat_names,
    )

    raw = _call_llm(
        prompt,
        max_tokens=2000,
        step_label=f"srt_topic_gen:{video_id}",
        query_id=query_id,
    )
    if not raw:
        return []

    # Parse JSON array from response
    try:
        start = raw.find("[")
        end = raw.rfind("]") + 1
        if start >= 0 and end > start:
            topics = json.loads(raw[start:end])
            if isinstance(topics, list):
                # Validate each topic has required fields
                valid: List[Dict[str, Any]] = []
                for t in topics:
                    if isinstance(t, dict) and t.get("title"):
                        valid.append({
                            "title": str(t["title"]).strip(),
                            "summary": str(t.get("summary") or "").strip(),
                            "detailed_summary": str(t.get("detailed_summary") or "").strip(),
                            "key_insights": t.get("key_insights") or [],
                            "categories": t.get("categories") or [],
                        })
                logger.info(
                    "module_9_3_external: generated %d topics from SRT for %s",
                    len(valid), video_id,
                )
                return valid
    except Exception as exc:
        logger.warning("module_9_3_external: JSON parse failed for SRT topics of %s: %s", video_id, exc)

    return []


# ---------------------------------------------------------------------------
# Persist SRT-generated topics to DB
# ---------------------------------------------------------------------------

def _persist_srt_topics(
    video_id: str,
    topics: List[Dict[str, Any]],
    candidate: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """
    Insert SRT-generated topics into topics table with transcript_source='srt'.
    Returns list of topic dicts enriched with topic_id and metadata (same format
    as _row_to_topic in module_9_3).
    """
    if not topics:
        return []

    persisted: List[Dict[str, Any]] = []
    conn = _get_conn()
    try:
        with conn.cursor() as cur:
            for t in topics:
                try:
                    cur.execute(
                        """
                        INSERT INTO topics
                            (source_id, source, title, summary, detailed_summary,
                             transcript_source, published_at)
                        VALUES (%s, 'youtube', %s, %s, %s, 'srt', NULL)
                        ON CONFLICT (source_id, title) DO UPDATE SET
                            summary = EXCLUDED.summary,
                            detailed_summary = EXCLUDED.detailed_summary,
                            transcript_source = EXCLUDED.transcript_source,
                            updated_at = NOW()
                        RETURNING topic_id
                        """,
                        (
                            video_id,
                            t["title"],
                            t.get("summary") or t.get("detailed_summary") or "",
                            t.get("detailed_summary") or "",
                        ),
                    )
                    row = cur.fetchone()
                    if not row:
                        continue
                    topic_id = row["topic_id"]

                    # Persist category classifications from LLM
                    try:
                        from src.category_classifier import parse_categories_from_llm, persist_topic_categories
                        raw_cats = t.get("categories", [])
                        cat_ids = parse_categories_from_llm(raw_cats, conn=conn)
                        if cat_ids:
                            persist_topic_categories(cur, topic_id, cat_ids)
                    except Exception as cat_exc:
                        logger.warning("Category persist failed for SRT topic %s: %s", topic_id, cat_exc)

                    # Build topic dict matching _row_to_topic format from module_9_3
                    persisted.append({
                        "topic_id": topic_id,
                        "source_id": video_id,
                        "source": "youtube",
                        "title": t["title"],
                        "summary": t.get("summary") or "",
                        "detailed_summary": t.get("detailed_summary") or "",
                        "key_insights": t.get("key_insights") or [],
                        "tags": [],
                        "personas": [],
                        "video_title": candidate.get("title") or "",
                        "channel_name": candidate.get("channel_title") or "",
                        "channel_trust_tag": "",
                        "channel_score": None,
                        "published_at": "",
                        "transcript_quality_score": None,
                    })
                except Exception as exc:
                    logger.warning(
                        "module_9_3_external: failed to persist SRT topic '%s' for %s: %s",
                        t.get("title", "?"), video_id, exc,
                    )
        conn.commit()
    except Exception as exc:
        logger.warning("module_9_3_external: DB error persisting SRT topics for %s: %s", video_id, exc)
        try:
            conn.rollback()
        except Exception:
            pass
    finally:
        from src.db_pool import _get_bg_pool
        _get_bg_pool().putconn(conn)

    return persisted


# ---------------------------------------------------------------------------
# Check which existing videos lack topics (for SRT generation)
# ---------------------------------------------------------------------------

def _find_existing_videos_without_topics(video_ids: List[str]) -> List[str]:
    """Return video_ids from the list that exist in DB but have no rows in topics table."""
    if not video_ids:
        return []
    conn = _get_conn()
    try:
        with conn.cursor() as cur:
            placeholders = ", ".join(["%s"] * len(video_ids))
            cur.execute(
                f"""
                SELECT v.yt_video_id
                FROM videos v
                WHERE v.yt_video_id IN ({placeholders})
                  AND NOT EXISTS (
                      SELECT 1 FROM topics t WHERE t.source_id = v.yt_video_id
                  )
                """,
                video_ids,
            )
            return [r["yt_video_id"] for r in (cur.fetchall() or [])]
    except Exception as exc:
        logger.warning("module_9_3_external: error checking videos without topics: %s", exc)
        return []
    finally:
        from src.db_pool import _get_bg_pool
        _get_bg_pool().putconn(conn)


# ---------------------------------------------------------------------------
# Parallel SRT download + topic generation for a batch of videos
# ---------------------------------------------------------------------------

def _process_videos_srt_topics(
    candidates: List[Dict[str, Any]],
    *,
    query_id: str = "-",
    max_workers: int = 2,
) -> List[Dict[str, Any]]:
    """
    Download SRT and generate topics for a batch of video candidates in parallel.
    Returns combined list of all generated external topic dicts.
    """
    if not candidates:
        return []

    all_external_topics: List[Dict[str, Any]] = []

    # M3 is on the live AI PIS user-query path (request thread). It's also
    # SRT-only — there is no synchronous Whisper available within request
    # lifetime, so SRT reliability is non-negotiable. We prefer RapidAPI here
    # because (a) it hides our egress IP behind RapidAPI's fleet, eliminating
    # the YouTube ban surface for repeated bursty queries, and (b) M3 only
    # uses the *text* of the SRT for LLM topic generation, so RapidAPI's
    # thinner schema is functionally equivalent. yt-dlp remains the fallback.
    prefer_rapidapi = True
    try:
        v = (get_setting_value("M3_PREFER_RAPIDAPI", "true") or "true").strip().lower()
        prefer_rapidapi = v in {"1", "true", "yes", "on"}
    except Exception:
        prefer_rapidapi = True

    def _process_one(c: Dict[str, Any]) -> List[Dict[str, Any]]:
        vid = c["video_id"]
        # Stagger requests to avoid 429 rate limiting on either provider.
        time.sleep(random.uniform(1.0, 3.0))

        # Use the shared SRT fetcher: RapidAPI → youtube-transcript-api (anon → cookies).
        # yt-dlp is no longer in this path (zero rescues, only 429 storms).
        from src.agents.srt_fetcher import fetch_srt as _shared_fetch
        srt_path, _reason, _extras = _shared_fetch(vid)

        if not srt_path:
            logger.info(
                "module_9_3_external: no transcript for %s (reason=%s), skipping topic gen",
                vid, _reason,
            )
            return []

        # Step 2: Read and clean SRT text
        srt_text = _read_srt_text(srt_path)
        if not srt_text or len(srt_text.strip()) < 50:
            logger.info("module_9_3_external: transcript text too short for %s, skipping", vid)
            return []

        # Step 3: Generate topics via LLM
        topics = _generate_topics_from_srt(
            video_id=vid,
            video_title=c.get("title") or "",
            channel_name=c.get("channel_title") or "",
            srt_text=srt_text,
            query_id=query_id,
        )
        if not topics:
            return []

        # Step 4: Persist to DB
        persisted = _persist_srt_topics(vid, topics, c)
        return persisted

    # Run in parallel with ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(_process_one, c): c["video_id"] for c in candidates}
        for future in as_completed(futures):
            vid = futures[future]
            try:
                topics = future.result()
                if topics:
                    all_external_topics.extend(topics)
                    _ext_logger.info(
                        "SRT_TOPIC_GEN_DONE | query_id=%s | video_id=%s | topics=%d",
                        query_id, vid, len(topics),
                    )
            except Exception as exc:
                logger.warning(
                    "module_9_3_external: SRT topic processing failed for %s: %s",
                    vid, exc,
                )

    logger.info(
        "module_9_3_external: SRT topic generation complete | videos=%d | topics=%d | query_id=%s",
        len(candidates), len(all_external_topics), query_id,
    )
    return all_external_topics


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _first_thumb_url(thumbnails: Any) -> Optional[str]:
    if isinstance(thumbnails, list):
        for t in thumbnails:
            try:
                u = t.get("url") if isinstance(t, dict) else None
                if isinstance(u, str) and u.strip():
                    return u.strip()
            except Exception:
                continue
    return None


def _parse_length_text(value: Optional[str]) -> Optional[int]:
    """Parse '12:34' or '1:02:30' into total seconds."""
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
