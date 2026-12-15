"""
System-topic classifier for videos.

Classifies videos into system_topics via LLM. When the LLM suggests a new
topic NOT in the master list, it is inserted into suggested_system_topics
(status='pending') for admin approval — never auto-created.

Provides:
  - fetch_active_system_topics()         -> cached list of {id, name, slug}
  - invalidate_cache()                   -> clear in-memory cache
  - classify_video_system_topics()       -> main entry point
  - parse_system_topics_from_llm()       -> map LLM output to IDs / suggestions
  - persist_video_system_topics()        -> INSERT ON CONFLICT DO UPDATE
"""

import json
import logging
import os
import re
import time
from typing import Any, Dict, List, Optional

import httpx
from psycopg.rows import dict_row

try:
    from src.settings_provider import get_secret, get_setting_value
except Exception:
    get_secret = lambda k, d=None: os.getenv(k, d)
    get_setting_value = lambda k, d=None: os.getenv(k, d)

try:
    from src.llm_usage_tracker import track_llm_usage, extract_usage
except Exception:
    track_llm_usage = lambda **kwargs: None
    extract_usage = lambda resp_json: {}

logger = logging.getLogger("system_topic_classifier")

_PROMPTS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "prompts"))
_DEFAULT_MODEL = "google/gemini-2.5-flash"

# ---------------------------------------------------------------------------
# DB helper
# ---------------------------------------------------------------------------

def _get_conn():
    from src.db_pool import _get_bg_pool
    return _get_bg_pool().getconn()


def _put_conn(conn):
    from src.db_pool import _get_bg_pool
    _get_bg_pool().putconn(conn)


def _load_prompt_file(filename: str) -> str:
    path = os.path.join(_PROMPTS_DIR, filename)
    if not os.path.exists(path):
        raise FileNotFoundError(f"Prompt file not found at {path}")
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------------------
# Cache – active system topics (5 min TTL)
# ---------------------------------------------------------------------------

_CACHE: Optional[List[Dict[str, Any]]] = None
_CACHE_TS: float = 0.0
_CACHE_TTL = 300  # seconds


def fetch_active_system_topics(conn=None) -> List[Dict[str, Any]]:
    """Return active system topics. Caches for 5 min."""
    global _CACHE, _CACHE_TS

    now = time.time()
    if _CACHE is not None and (now - _CACHE_TS) < _CACHE_TTL:
        return _CACHE

    close_conn = False
    if conn is None:
        conn = _get_conn()
        close_conn = True
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT id, name, slug FROM system_topics WHERE active = TRUE ORDER BY name"
            )
            rows = cur.fetchall() or []
            result = [{"id": r["id"], "name": r["name"], "slug": r["slug"]} for r in rows]
            _CACHE = result
            _CACHE_TS = now
            return result
    finally:
        if close_conn:
            _put_conn(conn)


def invalidate_cache():
    """Clear the in-memory system-topic cache."""
    global _CACHE, _CACHE_TS
    _CACHE = None
    _CACHE_TS = 0.0


# ---------------------------------------------------------------------------
# LLM call
# ---------------------------------------------------------------------------

def _call_llm(prompt: str) -> str:
    """Call OpenRouter and return the assistant message content."""
    api_key = get_secret("OPENROUTER_API_KEY") or os.getenv("OPENROUTER_API_KEY")
    model = get_setting_value("OPENROUTER_MODEL") or os.getenv("OPENROUTER_MODEL", _DEFAULT_MODEL)

    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY not configured")

    t0 = time.time()
    resp = httpx.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3,
        },
        timeout=60.0,
    )
    elapsed_ms = int((time.time() - t0) * 1000)
    if resp.status_code != 200:
        track_llm_usage(module="system_topic_classifier", step_label="classify_system_topics",
                        model=model, http_status=resp.status_code, latency_ms=elapsed_ms,
                        error=f"HTTP {resp.status_code}")
    resp.raise_for_status()
    resp_json = resp.json()
    track_llm_usage(module="system_topic_classifier", step_label="classify_system_topics",
                    model=model, http_status=resp.status_code, latency_ms=elapsed_ms,
                    **extract_usage(resp_json))
    return resp_json["choices"][0]["message"]["content"]


# ---------------------------------------------------------------------------
# Parse & persist
# ---------------------------------------------------------------------------

def parse_system_topics_from_llm(
    raw_text: str,
    known_topics: List[Dict[str, Any]],
    conn,
    yt_video_id: str,
) -> Dict[str, list]:
    """
    Parse LLM JSON response into matched IDs and suggested topics.

    Returns {"mapped": [system_topic_id, ...], "suggested": [{"name": ..., "reason": ...}, ...]}
    """
    # Strip markdown fences if present
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        logger.warning("Failed to parse LLM response as JSON: %.200s", raw_text)
        return {"mapped": [], "suggested": []}

    matched_topics = data.get("system_topics", [])
    suggested_raw = data.get("suggested", [])

    # Build lookup: lowercase name -> topic dict
    name_to_topic = {t["name"].lower(): t for t in known_topics}

    mapped_ids: List[int] = []
    suggested: List[Dict[str, str]] = []

    # --- resolve known topics ---
    for topic_name in matched_topics:
        if not isinstance(topic_name, str):
            continue
        name_lower = topic_name.strip().lower()

        # Exact match
        if name_lower in name_to_topic:
            mapped_ids.append(name_to_topic[name_lower]["id"])
            continue

        # Fuzzy substring match
        fuzzy_match = None
        for known_name, t in name_to_topic.items():
            if known_name in name_lower or name_lower in known_name:
                fuzzy_match = t["id"]
                break
        if fuzzy_match:
            mapped_ids.append(fuzzy_match)
        else:
            logger.info("LLM returned unknown system topic '%s' — skipping (not in known list)", topic_name)

    # --- resolve suggested new topics ---
    for entry in suggested_raw:
        if not isinstance(entry, str):
            continue
        # Expected format: "NEW: Topic Name|reason"
        entry = entry.strip()
        if entry.upper().startswith("NEW:"):
            entry = entry[4:].strip()

        parts = entry.split("|", 1)
        name = parts[0].strip()
        reason = parts[1].strip() if len(parts) > 1 else ""

        if not name:
            continue

        _insert_suggested_topic(conn, name, reason, yt_video_id)
        suggested.append({"name": name, "reason": reason})

    # Deduplicate mapped IDs
    mapped_ids = list(dict.fromkeys(mapped_ids))

    return {"mapped": mapped_ids, "suggested": suggested}


def persist_video_system_topics(
    cur,
    yt_video_id: str,
    system_topic_ids: List[int],
    confidence: float = 1.0,
) -> None:
    """Insert video -> system_topic mappings. Updates confidence on conflict."""
    for tid in system_topic_ids:
        try:
            cur.execute(
                """
                INSERT INTO video_system_topic_mappings (yt_video_id, system_topic_id, confidence)
                VALUES (%s, %s, %s)
                ON CONFLICT (yt_video_id, system_topic_id)
                DO UPDATE SET confidence = EXCLUDED.confidence
                """,
                (yt_video_id, tid, confidence),
            )
        except Exception as exc:
            logger.warning(
                "Failed to persist video_system_topic_mapping (%s, %s): %s",
                yt_video_id, tid, exc,
            )


def _insert_suggested_topic(conn, name: str, reason: str, yt_video_id: str) -> None:
    """Insert a suggested system topic for admin review."""
    close_conn = False
    if conn is None:
        conn = _get_conn()
        close_conn = True
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO suggested_system_topics
                    (name, status, suggested_by, source_video_id, reason)
                VALUES (%s, 'pending', 'llm', %s, %s)
                ON CONFLICT DO NOTHING
                """,
                (name.strip(), yt_video_id, reason),
            )
        conn.commit()
        logger.info("Inserted suggested system topic: '%s' (video=%s)", name, yt_video_id)
    except Exception as exc:
        logger.warning("Failed to insert suggested topic '%s': %s", name, exc)
    finally:
        if close_conn:
            _put_conn(conn)


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def classify_video_system_topics(
    yt_video_id: str,
    conn=None,
    *,
    summary_override: Optional[str] = None,
    key_insights_override: Optional[str] = None,
) -> Dict[str, list]:
    """
    Classify a video into system topics via LLM.

    By default reads ``video_texts.merged_text`` + ``video_texts.key_insights``
    as the input summary (the diarization-pipeline's authoritative source).

    For paths where a different text source is more appropriate (e.g. the
    SRT-article path runs *before* Whisper has produced merged_text — see
    ``src/jobs/srt_backfill_cron.py``), pass ``summary_override`` /
    ``key_insights_override`` to bypass the DB read entirely. The classifier
    only uses these to build the LLM prompt; nothing is written to
    ``video_texts``, so this stays side-effect-free.

    Returns {"mapped": [system_topic_id, ...], "suggested": [{"name": ..., "reason": ...}, ...]}
    """
    close_conn = False
    if conn is None:
        conn = _get_conn()
        close_conn = True

    try:
        # 1. Fetch video metadata (always needed for title; merged_text only
        #    when no override was supplied).
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT title FROM videos WHERE yt_video_id = %s",
                (yt_video_id,),
            )
            video_row = cur.fetchone()
            if not video_row:
                logger.warning("Video not found: %s", yt_video_id)
                return {"mapped": [], "suggested": []}

            text_row = None
            if summary_override is None or key_insights_override is None:
                cur.execute(
                    "SELECT merged_text, key_insights FROM video_texts WHERE yt_video_id = %s",
                    (yt_video_id,),
                )
                text_row = cur.fetchone()

        title = video_row["title"] or ""

        if summary_override is not None:
            summary = summary_override or ""
        else:
            summary = (text_row["merged_text"] if text_row else "") or ""

        if key_insights_override is not None:
            key_insights = key_insights_override or ""
        else:
            key_insights = ""
            if text_row and text_row.get("key_insights"):
                ki = text_row["key_insights"]
                if isinstance(ki, list):
                    key_insights = "\n".join(f"- {i}" for i in ki)
                elif isinstance(ki, str):
                    key_insights = ki

        # 2. Fetch active system topics
        system_topics = fetch_active_system_topics(conn)
        if not system_topics:
            logger.warning("No active system topics found — skipping classification")
            return {"mapped": [], "suggested": []}

        # PORT FIX (team defect #42, 2026-12-14): one name per line. Joined with
        # ", " the list was ambiguous, because "Ideas, Opportunities &
        # Money-Making" contains a comma and read as two topics.
        topic_names = "\n".join(f"- {t['name']}" for t in system_topics)

        # 3. Build prompt
        template = _load_prompt_file("system_topic_classification_prompt.txt")
        prompt = template.format(
            system_topic_names=topic_names,
            title=title,
            summary=summary[:3000],  # cap to avoid token overflow
            key_insights=key_insights[:1500],
        )

        # 4. Call LLM
        raw_response = _call_llm(prompt)
        logger.debug("LLM response for %s: %.500s", yt_video_id, raw_response)

        # 5. Parse response
        result = parse_system_topics_from_llm(raw_response, system_topics, conn, yt_video_id)

        # 6. Persist known-topic mappings
        if result["mapped"]:
            with conn.cursor() as cur:
                persist_video_system_topics(cur, yt_video_id, result["mapped"])
            conn.commit()

        logger.info(
            "Classified video %s: %d mapped, %d suggested",
            yt_video_id, len(result["mapped"]), len(result["suggested"]),
        )
        return result

    except Exception as exc:
        logger.error("classify_video_system_topics failed for %s: %s", yt_video_id, exc, exc_info=True)
        return {"mapped": [], "suggested": []}
    finally:
        if close_conn:
            _put_conn(conn)
