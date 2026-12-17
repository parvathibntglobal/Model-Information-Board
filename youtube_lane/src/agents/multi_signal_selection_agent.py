"""
Multi-Signal Video Selection Agent

Replacement for the AI-only home_recommendation_selection_agent that scores
videos on 7 independent signals: AI relevance, virality, user interest,
breaking news, channel quality, sentiment, and content velocity.

This agent:
  1. Fetches unscored videos from the DB
  2. Pre-computes virality + user interest scores (no LLM needed)
  3. Enriches video payloads with channel scoring + engagement data
  4. Sends batches to LLM for multi-signal evaluation
  5. Computes composite importance score
  6. Persists all scores + decisions to DB

Can be run:
  - Standalone via: python -m src.agents.multi_signal_selection_agent
  - As a job via: src/jobs/multi_signal_scoring_job.py
  - Integrated into existing collection pipelines

Does NOT modify existing files — works alongside the current selection agent.
"""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx
from src.services import llm_waiting  # PORT FIX (ours, #795 review)

logger = logging.getLogger("yt.multi_signal_selection")


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

CHUNK_SIZE = int(os.getenv("MULTI_SIGNAL_CHUNK_SIZE", "20"))
ROUND3_OVERTURN_MIN_AI = 8  # PORT FIX #7: the team's strong_ai bar (src/scoring/importance.py)
LLM_TIMEOUT = int(os.getenv("MULTI_SIGNAL_LLM_TIMEOUT", "90"))


def _get_api_key() -> str:
    try:
        from src.settings_provider import get_secret
        return get_secret("OPENROUTER_API_KEY") or os.getenv("OPENROUTER_API_KEY") or ""
    except Exception:
        return os.getenv("OPENROUTER_API_KEY") or ""


def _get_model() -> str:
    try:
        from src.settings_provider import get_setting_value
        return get_setting_value("OPENROUTER_MODEL") or os.getenv("OPENROUTER_MODEL") or "google/gemini-2.5-flash"
    except Exception:
        return os.getenv("OPENROUTER_MODEL") or "google/gemini-2.5-flash"


def _get_api_url() -> str:
    try:
        from src.settings_provider import get_setting_value
        return get_setting_value("OPENROUTER_API_URL") or os.getenv("OPENROUTER_API_URL") or "https://openrouter.ai/api/v1/chat/completions"
    except Exception:
        return "https://openrouter.ai/api/v1/chat/completions"


def _load_prompt() -> str:
    path = Path(__file__).resolve().parents[2] / "prompts" / "multi_signal_selection_prompt.txt"
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

def _get_db_connection():
    """Get a fresh, healthy DB connection from the pool."""
    try:
        from src.db_pool import _get_bg_pool
        conn = _get_bg_pool().getconn()
        try:
            conn.execute("SELECT 1")
            if conn.info.transaction_status != 0:  # IDLE = 0
                logger.debug("Clearing stale transaction state on pooled connection")
                conn.rollback()
        except Exception as health_err:
            logger.warning("Pooled connection failed health check (%s), discarding and getting fresh one", health_err)
            try:
                _get_bg_pool().putconn(conn, close=True)
            except Exception:
                pass
            conn = _get_bg_pool().getconn()
            logger.info("Got fresh DB connection from pool after discard")
        return conn
    except Exception as exc:
        logger.error("Failed to get DB connection from pool: %s", exc)
        raise RuntimeError(f"DB connection failed: {exc}")


def _return_db_connection(conn):
    try:
        from src.db_pool import _get_bg_pool
        _get_bg_pool().putconn(conn)
    except Exception as exc:
        logger.warning("Failed to return connection to pool: %s", exc)


# ---------------------------------------------------------------------------
# Fetch unscored videos
# ---------------------------------------------------------------------------

def fetch_unscored_videos(
    limit: int = 200,
    status_filter: Optional[str] = None,
    recent_hours: int = 0,
    video_ids: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Fetch videos to score, prioritizing:
      1. Explicit video_ids (highest priority) — if provided, scopes to exactly those videos
      2. Recent videos (last N hours) — always rescore even if already scored
      3. Unscored videos — newest first

    Args:
        limit: max videos to return
        status_filter: only this status
        recent_hours: if > 0, include recently added videos even if already scored
        video_ids: if provided, only fetch rows whose yt_video_id is in this list
                   (overrides recent_hours / importance_score filters)
    """
    conn = _get_db_connection()
    try:
        from psycopg.rows import dict_row
        with conn.cursor(row_factory=dict_row) as cur:
            params: list = []
            if video_ids:
                # Explicit scoping to the exact videos from the caller (e.g., current run)
                where = "WHERE v.yt_video_id = ANY(%s::text[])"
                params.append(list(video_ids))
            elif recent_hours > 0:
                where = "WHERE (v.created_at >= NOW() - INTERVAL '%s hours' OR v.importance_score IS NULL)" % recent_hours
            else:
                where = "WHERE v.importance_score IS NULL"

            if status_filter:
                where += " AND v.status::text = %s"
                params.append(status_filter)
            elif not video_ids:
                # When a specific video_ids list is provided we trust the caller;
                # only apply the broad status allowlist for unscoped fetches.
                where += " AND v.status::text IN ('NEW', 'SELECTED', 'AI_FILTERED', 'SKIPPED', 'COMPLETED', 'TRANSCRIBED')"

            params.append(limit)

            cur.execute(f"""
                SELECT
                    v.yt_video_id, v.title, v.description, v.language,
                    v.duration_sec, v.yt_channel_id, v.view_count,
                    v.like_count, v.comment_count, v.published_at,
                    v.status::text AS status, v.engagement_tag, v.tags,
                    v.relevance_score, v.relevance_rationale,
                    v.matched_keywords, v.keyword_relevance_score,
                    v.watch_url, v.prev_view_count,
                    v.selection_status::text AS selection_status,
                    v.feed_type,
                    COALESCE(c.score, 0) AS channel_score,
                    COALESCE(c.trust_tag, 'unknown') AS channel_trust_tag,
                    COALESCE(c.channel_type, 'unknown') AS channel_type
                FROM videos v
                LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                {where}
                ORDER BY v.created_at DESC
                LIMIT %s
            """, params)
            return cur.fetchall() or []
    finally:
        _return_db_connection(conn)


# ---------------------------------------------------------------------------
# Build LLM payload
# ---------------------------------------------------------------------------

def build_llm_payload(
    videos: List[Dict[str, Any]],
    pre_scores: Dict[str, Dict[str, float]],
) -> List[Dict[str, Any]]:
    """
    Build the payload array for the multi-signal LLM prompt.

    Args:
        videos: Raw DB rows
        pre_scores: Mapping of yt_video_id -> {virality_score, user_interest_score}
    """
    from src.scoring.virality import compute_view_velocity

    payload = []
    for v in videos:
        vid = v.get("yt_video_id", "")
        pre = pre_scores.get(vid, {})

        # Compute view velocity and age at runtime
        velocity = compute_view_velocity(v.get("view_count"), v.get("published_at"))

        # Compute days since upload for recency signal
        pub = v.get("published_at")
        days_old = None
        published_date = None
        if pub:
            try:
                from datetime import datetime, timezone
                p = pub if pub.tzinfo else pub.replace(tzinfo=timezone.utc)
                days_old = (datetime.now(timezone.utc) - p).days
                published_date = pub.strftime("%Y-%m-%d")
            except Exception:
                pass

        item = {
            "videoId": vid,
            "title": v.get("title") or "",
            "description": (v.get("description") or "")[:400],
            "language": (v.get("language") or "").lower(),
            "durationSec": v.get("duration_sec"),
            "channelId": v.get("yt_channel_id"),
            "viewCount": v.get("view_count"),
            "viewVelocity": velocity,
            "publishedDate": published_date,
            "daysOld": days_old,
            "badges": v.get("tags") or [],
            "channelType": v.get("channel_type"),
            "contentOrigin": "promotional" if v.get("channel_type") == "official_company" else None,
            "engagementTag": v.get("engagement_tag"),
            "viralityScore": round(pre.get("virality_score", 0), 1),
            "userInterestScore": round(pre.get("user_interest_score", 0), 1),
            "channelScore": v.get("channel_score"),
            "channelTrustTag": v.get("channel_trust_tag"),
            "keywordRelevanceScore": v.get("keyword_relevance_score"),
            # LANE RULE 4 (ours): the prompt prefers podcasts/interviews from these sources
            "feedType": v.get("feed_type"),
        }
        payload.append(item)
    return payload


# ---------------------------------------------------------------------------
# Call LLM
# ---------------------------------------------------------------------------

def call_llm(prompt: str, videos: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Send a batch to the LLM and parse multi-signal decisions.
    Uses synchronous httpx to avoid async event loop conflicts.
    """
    api_key = _get_api_key()
    model = _get_model()
    api_url = _get_api_url()

    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY not configured")

    logger.info("LLM call: model=%s, videos=%d", model, len(videos))

    # Sanitize Decimal/date types for JSON serialization
    from decimal import Decimal
    def _sanitize(obj):
        if isinstance(obj, Decimal):
            return float(obj)
        if isinstance(obj, datetime):
            return obj.isoformat()
        if isinstance(obj, dict):
            return {k: _sanitize(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [_sanitize(v) for v in obj]
        return obj
    videos = _sanitize(videos)

    t0 = time.time()
    resp = httpx.post(
        api_url,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": prompt},
                {"role": "user", "content": json.dumps(videos)},
            ],
            "temperature": 0,
            "max_tokens": 16384,
            "response_format": {"type": "json_object"},
        },
        timeout=float(LLM_TIMEOUT),
    )
    elapsed = int((time.time() - t0) * 1000)
    logger.info("LLM response: status=%d, elapsed=%dms", resp.status_code, elapsed)

    # Track LLM usage if available
    try:
        from src.llm_usage_tracker import track_llm_usage, extract_usage
        track_llm_usage(
            module="multi_signal_selection",
            step_label="score_videos",
            model=model,
            http_status=resp.status_code,
            latency_ms=elapsed,
            **(extract_usage(resp.json()) if resp.status_code == 200 else {"error": f"HTTP {resp.status_code}"}),
        )
    except Exception:
        pass

    if resp.status_code != 200:
        raise RuntimeError(f"LLM returned {resp.status_code}: {resp.text[:300]}")

    # Parse response
    raw = resp.json()
    content = raw.get("choices", [{}])[0].get("message", {}).get("content", "{}")

    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        # Try to extract JSON from markdown fences
        import re
        match = re.search(r'```(?:json)?\s*(.*?)```', content, re.DOTALL)
        if match:
            parsed = json.loads(match.group(1))
        else:
            raise RuntimeError(f"Cannot parse LLM response as JSON: {content[:200]}")

    decisions = parsed.get("decisions", [])
    if not isinstance(decisions, list):
        raise RuntimeError(f"Expected 'decisions' array, got: {type(decisions)}")

    logger.info("LLM returned %d decisions", len(decisions))
    return decisions


# ---------------------------------------------------------------------------
# Persist scores to DB
# ---------------------------------------------------------------------------

def _persist_batch(batch: List[Dict[str, Any]]) -> int:
    """Persist a small batch of scores with a fresh connection. Returns count updated."""
    logger.debug("persist_batch: writing %d scores to DB", len(batch))
    conn = _get_db_connection()
    updated = 0
    try:
        with conn.cursor() as cur:
            for r in batch:
                vid = r.get("yt_video_id", "")
                if not vid:
                    continue

                importance = r.get("importance_score", 0)
                virality = r.get("virality_score", 0)
                interest = r.get("user_interest_score", 0)
                breakdown = json.dumps(r.get("breakdown", {}))
                status = r.get("final_status", r.get("status_recommendation", "SKIPPED"))
                reason = r.get("reason", "")[:200]
                rationale = r.get("rationale", "")[:200]

                signals = r.get("signals", {})
                ai_score = signals.get("ai_relevance", r.get("ai_relevance", 0))

                cur.execute("""
                    UPDATE videos SET
                        importance_score = %s,
                        virality_score = %s,
                        user_interest_score = %s,
                        importance_breakdown = %s::jsonb,
                        status = %s::video_status,
                        selection_status = COALESCE(selection_status,
                            CASE WHEN %s::video_status IN ('SELECTED','SKIPPED','AI_FILTERED')
                                 THEN %s::video_status ELSE NULL END),
                        relevance_score = COALESCE(%s, relevance_score),
                        reason = CASE WHEN %s = 'SELECTED' THEN %s ELSE reason END,
                        skip_reason = CASE WHEN %s = 'SKIPPED' THEN %s ELSE skip_reason END,
                        relevance_rationale = COALESCE(%s, relevance_rationale),
                        updated_at = NOW()
                    WHERE yt_video_id = %s
                """, (
                    importance, virality, interest, breakdown,
                    status, status, status,
                    ai_score if ai_score else None,
                    status, reason,
                    status, reason,
                    rationale if rationale else None,
                    vid,
                ))
                updated += 1
        conn.commit()
        logger.debug("persist_batch: committed %d updates", updated)
    except Exception as exc:
        logger.warning("persist_batch: commit failed (%s), rolling back", exc)
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    finally:
        _return_db_connection(conn)
    return updated


PERSIST_BATCH_SIZE = 20  # commit every N videos to avoid long-held connections


def keep_round1_skips(results: List[Dict[str, Any]], video_map: Dict[str, Dict[str, Any]]) -> int:
    """PORT FIX #7: a video whose first selection SKIPPED it keeps SKIPPED unless
    Round 3's AI-relevance signal is at least ROUND3_OVERTURN_MIN_AI. Changes
    results in place; returns how many were kept skipped.

    The first selection is read from selection_status, never from status
    (LANE RULE, anooj 2026-12-14): a heuristic fallback that ran because no model
    answered sets status but records no selection_status
    (home_recommendation_selection_agent, FALLBACK_RATIONALE), so it is not a
    decision Round 3 has to respect. On 2026-12-14 it had skipped all 38 Home
    videos of one run, and reading status kept 20 of them skipped."""
    kept = 0
    for r in results:
        prior = (video_map.get(r.get("yt_video_id", ""), {}).get("selection_status") or "").upper()
        ai_sig = float((r.get("signals") or {}).get("ai_relevance") or 0)
        if prior == "SKIPPED" and r.get("final_status") == "SELECTED" and ai_sig < ROUND3_OVERTURN_MIN_AI:
            r["final_status"] = "SKIPPED"
            r["reason"] = (
                f"Kept skipped: the first selection skipped it, and its AI relevance "
                f"({ai_sig:g}) is below {ROUND3_OVERTURN_MIN_AI}."
            )
            if isinstance(r.get("breakdown"), dict):
                r["breakdown"]["round1_skip_kept"] = True
            logger.info("ROUND3.keep_skip video=%s ai_relevance=%s", r.get("yt_video_id"), ai_sig)
            kept += 1
    return kept


def persist_scores(results: List[Dict[str, Any]]) -> int:
    """
    Write importance scores + breakdown to the videos table.

    Splits into small batches, each with a fresh DB connection,
    to avoid connection timeouts from PgBouncer / remote DB during
    long-running LLM scoring pipelines.

    Returns number of rows updated.
    """
    total_batches = (len(results) + PERSIST_BATCH_SIZE - 1) // PERSIST_BATCH_SIZE
    logger.info("Persisting %d scores in %d batches (batch_size=%d)", len(results), total_batches, PERSIST_BATCH_SIZE)

    updated = 0
    failed = 0

    for i in range(0, len(results), PERSIST_BATCH_SIZE):
        batch = results[i:i + PERSIST_BATCH_SIZE]
        batch_num = (i // PERSIST_BATCH_SIZE) + 1

        for attempt in range(2):  # retry once on connection loss
            try:
                count = _persist_batch(batch)
                updated += count
                logger.info("Batch %d/%d: persisted %d scores successfully", batch_num, total_batches, count)
                break
            except Exception as e:
                err_str = str(e).lower()
                if attempt == 0 and ("connection" in err_str or "lost" in err_str or "closed" in err_str or "abort" in err_str):
                    logger.warning("Batch %d/%d: connection lost (%s), retrying with fresh connection (attempt 2/2)...",
                                   batch_num, total_batches, e)
                    time.sleep(1)
                    continue
                # Second attempt failed or non-connection error
                logger.error("Batch %d/%d: failed to persist %d scores: %s", batch_num, total_batches, len(batch), e)
                failed += len(batch)
                break

    if failed:
        logger.warning("Persist complete: %d updated, %d failed out of %d total", updated, failed, len(results))
    else:
        logger.info("Persist complete: %d scores updated successfully", updated)
    return updated


# ---------------------------------------------------------------------------
# Main orchestrator
# ---------------------------------------------------------------------------

def run_multi_signal_selection(
    limit: int = 200,
    status_filter: Optional[str] = None,
    dry_run: bool = False,
    recent_hours: int = 6,
    video_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Main entry point: fetch, score, and persist multi-signal importance scores.

    Prioritizes recent videos (last N hours) — rescores them even if already scored.
    Then fills remaining limit with unscored videos (newest first).

    Args:
        limit: Max videos to process
        status_filter: Only process videos with this status (e.g., "NEW")
        dry_run: If True, compute scores but don't persist to DB
        recent_hours: Rescore videos added in the last N hours (default 6)
        video_ids: If provided, ONLY score this exact list of videos (overrides recent_hours).
                   Callers (e.g., per-run Round 3) should pass the specific IDs collected
                   in this run so scoring is scoped to those videos — not any recent ones.

    Returns:
        Summary dict with counts and stats
    """
    from src.scoring.virality import score_video_row as virality_score_row
    from src.scoring.user_interest import score_video_row as interest_score_row, get_cached_interests, clear_cache
    from src.scoring.importance import compute_importance_score

    logger.info("=== Multi-Signal Selection START (limit=%d, status=%s, recent=%dh, dry_run=%s, video_ids=%s) ===",
                limit, status_filter, recent_hours, dry_run,
                f"{len(video_ids)} scoped" if video_ids else "none")

    # PORT FIX (ours, #795 review): videos an unanswered call left waiting
    # (llm_waiting) join the next scoped run, through this same prompt. An
    # unscoped run reaches them anyway: they still have no importance_score.
    if video_ids and not dry_run:
        scoped = set(video_ids)
        rejoin = [w for w in llm_waiting.ids("multi_signal") if w not in scoped]
        if rejoin:
            logger.info("WAITING: %d video(s) left waiting by an earlier run rejoin", len(rejoin))
            video_ids = list(video_ids) + rejoin
            limit += len(rejoin)

    # 1. Fetch videos — scoped by video_ids (highest priority), else recent, else unscored
    videos = fetch_unscored_videos(limit=limit, status_filter=status_filter,
                                   recent_hours=recent_hours, video_ids=video_ids)
    if not videos:
        logger.info("No videos to score (no recent or unscored)")
        return {"total": 0, "selected": 0, "skipped": 0}

    logger.info("Fetched %d videos to score", len(videos))

    # 1b. Auto-select videos from trusted channels (skip LLM scoring)
    auto_selected: List[Dict[str, Any]] = []
    remaining_videos: List[Dict[str, Any]] = []

    for v in videos:
        trust_tag = (v.get("channel_trust_tag") or "unknown").lower()
        channel_score = float(v.get("channel_score") or 0)

        if trust_tag == "trusted":
            # Trusted channel + auto_select = true → instant SELECT
            vid = v.get("yt_video_id", "")
            logger.info("AUTO-SELECT: %s from trusted channel '%s' (score=%.1f)",
                        vid, v.get("channel_name") or v.get("yt_channel_id") or "?", channel_score)
            auto_selected.append({
                "yt_video_id": vid,
                "importance_score": 90.0,  # high score for trusted channels
                "virality_score": 0,
                "user_interest_score": 0,
                "final_status": "SELECTED",
                "reason": f"Auto-selected: trusted channel (score {channel_score:.0f}/100).",
                "rationale": "Channel has trusted tag with auto_select enabled.",
                "signals": {
                    "ai_relevance": 0, "virality": 0, "user_interest": 0,
                    "breaking_news": 0, "channel_quality": 10, "sentiment": 0, "content_velocity": 0,
                },
                "breakdown": {"auto_selected": True, "trust_tag": "trusted", "channel_score": channel_score},
            })
        else:
            remaining_videos.append(v)

    if auto_selected:
        logger.info("Auto-selected %d videos from trusted channels", len(auto_selected))
        # LANE RULE 1 (ours): a trusted channel's old video scores lower too.
        from src.agents.lane_rules import apply_age_decay
        apply_age_decay(auto_selected, {v["yt_video_id"]: v for v in videos})
        if not dry_run:
            persist_scores(auto_selected)

    videos = remaining_videos
    if not videos:
        logger.info("All videos were auto-selected from trusted channels")
        return {"total": len(auto_selected), "selected": len(auto_selected), "skipped": 0, "auto_selected": len(auto_selected)}

    # 1c. Refresh growth metrics (views/likes/comments) for each video before
    # pre-scoring, so virality_score is computed against fresh numbers — not
    # whatever stale snapshot was taken when the video was first ingested.
    #
    # This also writes a row to video_growth_snapshots and recomputes
    # engagement_tag (via the migration-064 trigger) for every video on its
    # way through the scorer. Skipping the per-video score recompute here
    # because we're about to compute it ourselves a few lines down.
    #
    # Gated by env flag MULTI_SIGNAL_REFRESH_GROWTH (default: true). Skipped
    # silently if RAPID_API_KEY is missing or the helper can't be imported.
    refresh_flag = os.getenv("MULTI_SIGNAL_REFRESH_GROWTH", "true").strip().lower()
    if refresh_flag in {"1", "true", "yes", "on"}:
        logger.info("=== Pre-score growth refresh: starting for %d videos ===", len(videos))
        try:
            from src.jobs.growth_tracker import refresh_video_stats  # type: ignore
            from src.db_pool import get_connection as _get_conn  # type: ignore

            # Resolve RAPID_API_KEY — env var first, then DB-stored secret
            # (matches the fallback used in subscription_feed_collector ROUND 2).
            rapid_key = os.getenv("RAPID_API_KEY") or ""
            if not rapid_key:
                try:
                    from src.settings_provider import get_secret as _gs
                    rapid_key = _gs("RAPID_API_KEY") or ""
                    if rapid_key:
                        logger.info("Pre-score growth refresh: RAPID_API_KEY loaded from settings_provider (env was empty)")
                except Exception as _se:
                    logger.debug("settings_provider lookup failed: %s", _se)
            if rapid_key:
                refreshed = 0
                fetch_failed = 0
                with _get_conn() as _gconn:
                    for idx, v in enumerate(videos, start=1):
                        vid = v.get("yt_video_id", "")
                        if not vid:
                            continue
                        logger.info("growth_refresh: [%d/%d] %s", idx, len(videos), vid)
                        stats = refresh_video_stats(
                            _gconn,
                            vid,
                            api_key=rapid_key,
                            host=os.getenv("RAPIDAPI_HOST", "yt-api.p.rapidapi.com"),
                            skip_score_recompute=True,  # we'll recompute below
                            source="multi_signal",
                        )
                        if stats:
                            # Mutate in place so virality_score_row sees fresh
                            # numbers in the next step.
                            if stats.get("view_count")    is not None: v["view_count"]    = stats["view_count"]
                            if stats.get("like_count")    is not None: v["like_count"]    = stats["like_count"]
                            if stats.get("comment_count") is not None: v["comment_count"] = stats["comment_count"]
                            if stats.get("engagement_tag")is not None: v["engagement_tag"]= stats["engagement_tag"]
                            if stats.get("views_per_hour")is not None: v["latest_views_per_hour"] = stats["views_per_hour"]
                            refreshed += 1
                        else:
                            fetch_failed += 1
                logger.info(
                    "=== Pre-score growth refresh DONE: %d ok / %d failed (of %d) ===",
                    refreshed, fetch_failed, len(videos),
                )
            else:
                logger.warning(
                    "Pre-score growth refresh skipped: MULTI_SIGNAL_REFRESH_GROWTH=true "
                    "but RAPID_API_KEY is empty"
                )
        except ImportError as ie:
            logger.warning(
                "Pre-score growth refresh skipped — import failed (likely migration 167 "
                "not applied or growth_tracker missing): %s", ie,
            )
        except Exception as gex:
            logger.warning("Pre-score growth refresh aborted (non-fatal): %s", gex, exc_info=True)
    else:
        logger.info(
            "Pre-score growth refresh DISABLED (MULTI_SIGNAL_REFRESH_GROWTH=%r)",
            refresh_flag,
        )

    # 2. Pre-compute virality + user interest (no LLM needed)
    clear_cache()
    user_interests = get_cached_interests()
    pre_scores: Dict[str, Dict[str, float]] = {}

    for v in videos:
        vid = v.get("yt_video_id", "")
        pre_scores[vid] = {
            "virality_score": virality_score_row(v),
            "user_interest_score": interest_score_row(v, interests=user_interests),
        }

    logger.info("Pre-computed scores for %d videos (avg virality=%.1f, avg interest=%.1f)",
                len(pre_scores),
                sum(s["virality_score"] for s in pre_scores.values()) / max(len(pre_scores), 1),
                sum(s["user_interest_score"] for s in pre_scores.values()) / max(len(pre_scores), 1))

    # 3. Build LLM payload and call in chunks
    prompt = _load_prompt()
    all_results: List[Dict[str, Any]] = []
    video_map = {v["yt_video_id"]: v for v in videos}

    # PORT FIX (ours, #795 review): a chunk no model answered because of our
    # own limits (the gate, or by hand) is decided by nothing: no score and no
    # status is written for it, and it waits for the next run. Any other
    # failure keeps the team's fallback below.
    waiting_now: Dict[str, str] = {}

    for i in range(0, len(videos), CHUNK_SIZE):
        chunk = videos[i:i + CHUNK_SIZE]
        chunk_payload = build_llm_payload(chunk, pre_scores)

        asked = llm_waiting.mark()
        try:
            decisions = call_llm(prompt, chunk_payload)
        except Exception as e:
            why = llm_waiting.not_answered_since(asked)
            if why:
                logger.warning("WAITING chunk %d-%d: not answered (%s)", i, i + len(chunk), why)
                for v in chunk:
                    waiting_now[v["yt_video_id"]] = why
                continue
            logger.warning("LLM call failed for chunk %d-%d: %s", i, i + len(chunk), e)
            # Fallback: use pre-computed scores only (no LLM)
            for v in chunk:
                vid = v["yt_video_id"]
                result = compute_importance_score(v, user_interests=user_interests)
                result["yt_video_id"] = vid
                result["final_status"] = result["status_recommendation"]
                result["rationale"] = result.get("reason", "")
                all_results.append(result)
            continue

        # 4. Merge LLM decisions with pre-computed scores
        for decision in decisions:
            vid = decision.get("videoId", "")
            video = video_map.get(vid)
            if not video:
                logger.debug("LLM returned unknown videoId: %s", vid)
                continue

            pre = pre_scores.get(vid, {})
            llm_scores = decision.get("scores", {})

            # Use LLM scores where available, fall back to pre-computed
            final_signals = {
                "ai_relevance": llm_scores.get("ai_relevance", 0),
                "virality": max(llm_scores.get("virality", 0), pre.get("virality_score", 0)),
                "user_interest": max(llm_scores.get("user_interest", 0), pre.get("user_interest_score", 0)),
                "breaking_news": llm_scores.get("breaking_news", 0),
                "channel_quality": llm_scores.get("channel_quality", 0),
                "sentiment": llm_scores.get("sentiment", 0),
                "content_velocity": llm_scores.get("content_velocity", 0),
            }

            # Cap breaking_news for old videos — LLM doesn't always know the real age
            pub = video.get("published_at")
            if pub:
                try:
                    p = pub if pub.tzinfo else pub.replace(tzinfo=timezone.utc)
                    days_old = (datetime.now(timezone.utc) - p).days
                    if days_old > 30:
                        # Video is over a month old — not breaking news
                        final_signals["breaking_news"] = min(final_signals["breaking_news"], 1)
                        final_signals["content_velocity"] = min(final_signals["content_velocity"], 2)
                    elif days_old > 7:
                        # Video is over a week old — cap breaking at 3
                        final_signals["breaking_news"] = min(final_signals["breaking_news"], 3)
                    elif days_old > 3:
                        # 3-7 days — cap at 5
                        final_signals["breaking_news"] = min(final_signals["breaking_news"], 5)
                except Exception:
                    pass

            # Compute final composite
            weights = {
                "ai_relevance": 0.25, "virality": 0.25, "user_interest": 0.15,
                "breaking_news": 0.15, "channel_quality": 0.10, "sentiment": 0.05, "content_velocity": 0.05,
            }
            composite = sum(final_signals[k] * weights[k] for k in weights) * 10
            composite = round(min(100.0, max(0.0, composite)), 2)

            all_results.append({
                "yt_video_id": vid,
                "importance_score": composite,
                "virality_score": pre.get("virality_score", 0),
                "user_interest_score": pre.get("user_interest_score", 0),
                "final_status": decision.get("status", "SKIPPED"),
                "reason": decision.get("reason", ""),
                "rationale": decision.get("rationale", ""),
                # LANE RULE 4 (ours): the model's label; read by lane_rules.apply_podcast_priority
                "format": decision.get("format"),
                "signals": final_signals,
                "breakdown": {
                    "signals": final_signals,
                    "weights": weights,
                    "composite": composite,
                    "llm_composite": decision.get("composite_score", 0),
                },
            })

    # 5. Handle videos not returned by LLM (fallback to pre-computed)
    returned_ids = {r["yt_video_id"] for r in all_results}
    for v in videos:
        vid = v["yt_video_id"]
        if vid not in returned_ids and vid not in waiting_now:  # waiting: decided by nothing
            result = compute_importance_score(v, user_interests=user_interests)
            result["yt_video_id"] = vid
            result["final_status"] = result["status_recommendation"]
            result["rationale"] = result.get("reason", "")
            all_results.append(result)

    # PORT FIX (team defect #7, anooj 2026-12-11: "fix both"): Round 3 may not
    # overturn a first-round SKIPPED on popularity alone. The subscriptions
    # collector passes every Round 1 video here, skipped ones included, and the
    # status written below is Round 3's own (the model's answer, or the code's
    # "any single signal >= 7" rule, where virality counts), so a popular video
    # Round 1 judged not about AI could come back SELECTED. A video stored as
    # SKIPPED stays SKIPPED unless its AI-relevance signal is at least 8, the
    # team's own "very strong AI signal" bar (src/scoring/importance.py,
    # strong_ai). The scores are still stored; only the status is kept.
    keep_round1_skips(all_results, video_map)

    # LANE RULES (ours, anooj 2026-12-11; src/agents/lane_rules.py): older
    # videos score lower (deleted past 60 days by the retention job), and a
    # news channel's video is skipped unless its score is very high. Rule 4
    # (2026-12-15): a podcast or interview from Home, Subscriptions or a keyword
    # search scores x1.5, after the age factor and after the news bar (a news
    # channel still needs 80 on its own score), before the duplicate pick.
    # 2026-12-16: an educational video is raised the same way, and rule 5 skips
    # a Home video whose AI relevance is below the bar, before the raise.
    from src.agents.lane_rules import (
        apply_age_decay,
        apply_podcast_priority,
        home_needs_ai,
        run_duplicate_resolution,
        skip_news_channels,
    )
    aged = apply_age_decay(all_results, video_map)
    news_skipped = skip_news_channels(all_results, video_map)
    home = home_needs_ai(all_results, video_map)
    podcasts = apply_podcast_priority(all_results, video_map)
    logger.info(
        "LANE_RULES age_lowered=%d news_skipped=%d home_not_ai=%d home_ai_unknown=%d "
        "format_raised=%d format_unknown=%d",
        aged, news_skipped, home["skipped"], home["unknown"],
        podcasts["raised"], podcasts["unknown"],
    )

    # 6. Persist
    if not dry_run:
        persist_scores(all_results)
        # PORT FIX (ours, #795 review): the unanswered wait; the decided leave the list.
        if waiting_now:
            llm_waiting.add("multi_signal", list(waiting_now), next(iter(waiting_now.values())))
        llm_waiting.done("multi_signal", [r["yt_video_id"] for r in all_results])
        # LANE RULE 3: one video per same-content group across accounts.
        dup = run_duplicate_resolution()
        logger.info("LANE_RULES duplicates groups=%d dropped=%d", dup["groups"], dup["dropped"])

    selected = sum(1 for r in all_results if r.get("final_status") == "SELECTED")
    skipped = sum(1 for r in all_results if r.get("final_status") == "SKIPPED")

    total_all = len(all_results) + len(auto_selected)
    total_selected = selected + len(auto_selected)

    summary = {
        "total": total_all,
        "selected": total_selected,
        "skipped": skipped,
        "auto_selected": len(auto_selected),
        "llm_scored": len(all_results),
        "avg_importance": round(sum(r.get("importance_score", 0) for r in all_results) / max(len(all_results), 1), 1),
        "dry_run": dry_run,
        "waiting": len(waiting_now),  # not answered; nothing written, scored next run
    }
    logger.info("=== Multi-Signal Selection DONE: %s ===", summary)
    return summary


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

    try:
        from dotenv import load_dotenv
        load_dotenv()
    except Exception:
        pass

    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 50
    status = sys.argv[2] if len(sys.argv) > 2 else None
    dry = "--dry-run" in sys.argv

    result = run_multi_signal_selection(limit=limit, status_filter=status, dry_run=dry)
    print(json.dumps(result, indent=2))
