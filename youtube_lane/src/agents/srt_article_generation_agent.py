"""
SRT-based article generator (stop-gap until diarization completes).

Counterpart to ``src/agents/article_generation_agent.py``. Reads the video's
SRT text directly (rehydrating from S3 if the local copy was reaped by
``srt_backup_cron``), asks the LLM to write an article without any speaker
attribution, and persists it as ``video_articles`` row with ``source='srt'``.

Skips a video when a ``source='transcription'`` row already exists for it —
the feeds API would surface that row instead, so paying for an SRT version
would be wasted LLM cost.

Reuses ``_persist_article`` from the diarization agent (which now accepts a
``source`` kwarg) so the persistence path stays single-source-of-truth.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import psycopg
    from psycopg.rows import dict_row
except Exception:
    psycopg = None  # type: ignore

from src.pipeline.youtube_transcriber.src.agentic.llm.openrouter_client import OpenRouterClient
from src.db_pool import get_bg_connection

try:
    from src.settings_provider import get_setting_value, get_secret  # type: ignore
except Exception:
    get_setting_value = lambda k, d=None: os.getenv(k, d)  # type: ignore
    get_secret = lambda k, d=None: os.getenv(k, d)  # type: ignore

# Reuse the persistence helper so both flows write through one INSERT path.
from src.agents.article_generation_agent import _persist_article
from src.agents.article_quote_check import check_quotes  # LANE RULE (anooj 2026-12-14)

logger = logging.getLogger("yt.srt_article_generation_agent")

_DEFAULT_MODEL = "google/gemini-2.5-flash"
# LANE RULE (anooj 2026-12-14): was 30_000, which cut 4 of the 24 stored
# articles' captions (the longest, 59,199 characters, to 51%), so the writer
# never saw the end of the longest talks. 150_000 characters is about 37k
# tokens. A longer caption is still cut, and the result says so
# ("transcript_cut_at") rather than passing for a whole one.
_SRT_MAX_CHARS = 150_000


def _load_prompt() -> str:
    """Load system prompt from prompts/article_generation_srt_prompt.md."""
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.abspath(os.path.join(here, "..", "..", "prompts", "article_generation_srt_prompt.md"))
    if not os.path.exists(path):
        raise FileNotFoundError(f"SRT article generation prompt not found at {path}")
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _get_model() -> str:
    return get_setting_value("OPENROUTER_MODEL") or os.getenv("OPENROUTER_MODEL") or _DEFAULT_MODEL


def _resolve_srt_path(video_id: str, db_srt_path: Optional[str]) -> Optional[str]:
    """Return a usable local SRT path for ``video_id``.

    Resolution order:
    1. The exact path stored in ``videos.srt_path`` if the file exists.
    2. ``downloads/{video_id}.srt`` (the canonical layout used by every writer).
    3. S3 fallback via ``src.services.srt_storage.fetch_srt_from_s3`` —
       rehydrates yesterday's SRTs that were uploaded then removed locally
       by ``srt_backup_cron``.
    """
    out_dir = Path(get_setting_value("AUDIO_DOWNLOAD_DIR", "downloads") or "downloads")

    if db_srt_path:
        try:
            p = Path(db_srt_path)
            if p.is_file() and p.stat().st_size > 0:
                return str(p)
        except Exception:
            pass

    canonical = out_dir / f"{video_id}.srt"
    try:
        if canonical.is_file() and canonical.stat().st_size > 0:
            return str(canonical)
    except Exception:
        pass

    try:
        from src.services.srt_storage import fetch_srt_from_s3
        return fetch_srt_from_s3(video_id, out_dir)
    except Exception:
        return None


def _read_srt_text(srt_path: str) -> str:
    """Strip SRT formatting (sequence numbers, timestamps) and return plain text.

    Mirrors ``src.ai_pis.module_9_3_external._read_srt_text`` but inlined here
    to avoid importing the AI PIS module on every article generation. Both
    implementations must stay in sync.
    """
    import re
    try:
        with open(srt_path, "r", encoding="utf-8") as f:
            raw = f.read()
    except Exception:
        return ""
    text_lines: List[str] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.isdigit():
            continue
        if re.match(r"\d{2}:\d{2}:\d{2}[,\.]\d{3}\s*-->\s*\d{2}:\d{2}:\d{2}[,\.]\d{3}", line):
            continue
        text_lines.append(line)
    return " ".join(text_lines)


def _fetch_srt_video_data(conn, video_id: str) -> Optional[Dict[str, Any]]:
    """Fetch the inputs the SRT article generator needs.

    Pulls video metadata, channel name, srt_path, and any topics + cheap
    enrichments already produced. Crucially does NOT touch ``transcripts``
    or ``video_speaker_assignments`` — diarization isn't done yet.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""
            SELECT v.yt_video_id, v.title, v.description, v.published_at,
                   v.thumbnail_url, v.srt_path,
                   c.name AS channel_name
            FROM videos v
            LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
            WHERE v.yt_video_id = %s
        """, (video_id,))
        video = cur.fetchone()
        if not video:
            return None

        # video_texts may already exist if some upstream produced it (rare for
        # the SRT path), but is optional — we're driving from SRT directly.
        cur.execute("""
            SELECT summary, key_insights, video_entities
            FROM video_texts
            WHERE yt_video_id = %s
        """, (video_id,))
        vt = cur.fetchone() or {}

        cur.execute("""
            SELECT title, summary, detailed_summary
            FROM topics
            WHERE source_id = %s AND source = 'youtube'
            ORDER BY topic_id
        """, (video_id,))
        topics = cur.fetchall() or []

    srt_path = _resolve_srt_path(video_id, video.get("srt_path"))
    if not srt_path:
        logger.info("srt_article: no SRT available for %s (local nor S3); skipping", video_id)
        return None

    srt_text = _read_srt_text(srt_path)
    if not srt_text or len(srt_text.strip()) < 200:
        logger.info("srt_article: SRT text too short for %s (len=%d); skipping", video_id, len(srt_text))
        return None

    return {
        "video": video,
        "srt_path": srt_path,
        "srt_text": srt_text,
        "summary": vt.get("summary"),
        "key_insights": vt.get("key_insights") or [],
        "video_entities": vt.get("video_entities") or [],
        "topics": topics,
    }


async def _generate_article_llm(system_prompt: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Single LLM call. Schema mirrors the diarization version but the input
    payload omits speaker_map / diarized_segments and uses the SRT text."""
    model = _get_model()

    user_payload = {
        "video_title": data["video"].get("title") or "",
        "channel_name": data["video"].get("channel_name") or "",
        "description": data["video"].get("description") or "",
        "published_at": str(data["video"].get("published_at") or ""),
        "transcript": (data["srt_text"] or "")[:_SRT_MAX_CHARS],
        "topics": [
            {"title": t["title"], "summary": t.get("summary") or t.get("detailed_summary") or ""}
            for t in data["topics"]
        ],
        "key_insights": data["key_insights"],
        "entities": data["video_entities"],
    }

    client = OpenRouterClient(model=model)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": json.dumps(user_payload, default=str)},
    ]
    result, _raw = await client.complete_json(
        messages,
        temperature=0.2,
        strict=True,
        caller="srt_article_generation_agent",
        extra_params={"max_tokens": 32000},
    )

    if not result or not isinstance(result, dict):
        logger.warning("srt_article: LLM returned invalid result for %s", data["video"].get("yt_video_id"))
        return None

    title = result.get("title")
    body = result.get("body")
    if not title or not body:
        logger.warning("srt_article: LLM returned article without title or body")
        return None

    return {
        "title": str(title).strip(),
        "summary": str(result.get("summary") or "").strip(),
        "body": str(body).strip(),
        "key_takeaways": result.get("key_takeaways") or [],
        "tags": result.get("tags") or [],
        # No speakers / speaker_map in the SRT path — write empty so feeds
        # rendering doesn't trip on missing fields.
        "speakers": [],
        "speaker_map": {},
    }


async def generate_srt_article_for_video(video_id: str, *, refresh: bool = False) -> Dict[str, Any]:
    """Generate a stop-gap, SRT-derived article for a single video.

    Skip rules:
    - If a ``source='transcription'`` row already exists for the video, skip
      (the feeds API would prefer it anyway — no point spending LLM cost).
    - If ``refresh=False`` and a ``source='srt'`` row already exists, skip.
    - If no SRT is reachable (local + S3), skip.

    Returns a summary dict. The caller in ``srt_backfill_cron`` schedules this
    via ``asyncio.run`` so each video is independent.
    """
    if psycopg is None:
        raise RuntimeError("psycopg is required for SRT article generation")

    # Phase 1: cheap DB checks.
    with get_bg_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT source FROM video_articles
                 WHERE yt_video_id = %s
                """,  # LANE RULE (approval step): an article of ANY status exists; pending or rejected ones are not rewritten (refresh=True does)
                (video_id,),
            )
            existing = {r["source"] for r in (cur.fetchall() or []) if r.get("source")}
        if "transcription" in existing:
            logger.info("srt_article: transcription article exists for %s; skipping SRT path", video_id)
            return {"ok": True, "skipped": True, "reason": "transcription_exists", "video_id": video_id}
        if not refresh and "srt" in existing:
            logger.info("srt_article: SRT article already exists for %s; skipping (no refresh)", video_id)
            return {"ok": True, "skipped": True, "reason": "srt_exists", "video_id": video_id}

        # Phase 2: fetch inputs (still inside same connection).
        data = _fetch_srt_video_data(conn, video_id)
    if not data:
        return {"ok": False, "error": "no_srt_or_metadata", "video_id": video_id}

    # Load prompt outside the DB connection.
    system_prompt = _load_prompt()

    # Phase 3: LLM call with no DB connection held.
    try:
        article = await _generate_article_llm(system_prompt, data)
    except Exception as exc:
        logger.error("srt_article: LLM call failed for %s: %s", video_id, exc)
        return {"ok": False, "error": str(exc), "video_id": video_id}

    if not article:
        return {"ok": False, "error": "empty_article", "video_id": video_id}

    # LANE RULE (anooj 2026-12-14): every quote must be the captions' own
    # words, checked by code against exactly the text the writer was given.
    # A failing article is refused and recorded, never corrected or stored.
    given = (data["srt_text"] or "")[:_SRT_MAX_CHARS]
    qc = check_quotes(article["body"], given)
    if qc["misses"]:
        _record_refusal(video_id, article, qc)
        logger.warning("srt_article: %d of %d quotes not in the captions for %s; refused",
                       len(qc["misses"]), qc["quotes"], video_id)
        return {"ok": False, "error": "unmatched_quotes", "video_id": video_id,
                "quotes": qc["quotes"], "misses": qc["misses"]}
    cut_at = _SRT_MAX_CHARS if len(data["srt_text"] or "") > _SRT_MAX_CHARS else None
    if cut_at:
        logger.warning("srt_article: captions for %s are %d characters; writer saw the first %d",
                       video_id, len(data["srt_text"]), cut_at)

    # Phase 4: persist with source='srt'.
    with get_bg_connection() as conn:
        try:
            _persist_article(conn, video_id, article, source="srt")
        except Exception as exc:
            logger.error("srt_article: persist failed for %s: %s", video_id, exc)
            return {"ok": False, "error": str(exc), "video_id": video_id}

    logger.info("srt_article: generated for %s — %s", video_id, article["title"][:80])
    return {
        "ok": True,
        "video_id": video_id,
        "source": "srt",
        "title": article["title"],
        "summary": article.get("summary") or "",
        "quotes": qc["quotes"],
        "transcript_cut_at": cut_at,
    }


_REFUSALS_DIR = Path(__file__).resolve().parents[2] / "var" / "article_refusals"


def _record_refusal(video_id: str, article: Dict[str, Any], qc: Dict[str, Any]) -> None:
    """LANE RULE: keep a refused article, with its misses, for the person to read."""
    from datetime import datetime, timezone
    try:
        _REFUSALS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        (_REFUSALS_DIR / f"{stamp}-{video_id}.json").write_text(
            json.dumps({"video_id": video_id, "refused_because": "unmatched_quotes",
                        "quotes": qc["quotes"], "misses": qc["misses"], "article": article},
                       ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:  # the refusal stands even if the record cannot be written
        logger.error("srt_article: could not record the refusal for %s: %s", video_id, exc)


__all__ = ["generate_srt_article_for_video"]
