"""
keyword_performance_cron.py — Keyword maintenance and mining jobs.

Entry points:
  run_keyword_performance_weekly() — D1/D2: promote/demote keywords + NER candidate mining (weekly)
  run_keyword_mining_daily()       — T4-4/D3: LLM keyword generation from fresh topic + video titles (daily)

Individual functions:
  promote_demote_keywords() — D1: auto-promote high-velocity secondaries, demote low-yield primaries, deactivate stale keywords
  mine_ner_candidates()     — D2: mine recent NER entities as candidate keywords
  mine_topic_title_keywords() — T4-4: generate keywords from topic titles (last 2 days)
  mine_topic_candidates()   — D3: generate keywords from video titles (last 2 days)

All functions are idempotent and safe to re-run.
Controlled by:
  ENABLE_KEYWORD_PERFORMANCE_CRON (env/setting, default True)
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("yt.keyword_performance_cron")


def _get_conn():
    from src.db_pool import get_bg_connection
    return get_bg_connection()


def promote_demote_keywords() -> Dict[str, Any]:
    """
    D1: Auto-manage keyword priority based on performance over recent windows.

    Rules:
    - High-velocity secondary → primary:
        secondary keyword with velocity_ratio > 2.5 over last 7 days
        (velocity_ratio = selections_per_day / target_daily_count)
    - Low-yield primary → secondary:
        primary keyword where total_selected < 20% of expected yield
        over 14 days (expected = target_daily_count * 14)
    - Stale keyword deactivation:
        any keyword where last_triggered_at > 30 days ago → is_active=FALSE,
        notes updated with deactivation reason

    Returns a summary dict.
    """
    promoted = 0
    demoted = 0
    deactivated = 0
    try:
        with _get_conn() as conn:
            with conn.cursor() as cur:
                # Promote: high-velocity secondaries (selections in last 7 days)
                cur.execute(
                    """
                    SELECT id, keyword, weight, target_daily_count
                    FROM relevance_keywords
                    WHERE is_active = TRUE
                      AND priority_type = 'secondary'
                      AND target_daily_count > 0
                    """
                )
                secondaries = cur.fetchall() or []
                for r in secondaries:
                    kid = r["id"]
                    tdc = int(r.get("target_daily_count") or 1)
                    # Count selections in last 7 days where this keyword was matched
                    cur.execute(
                        """
                        SELECT COUNT(*) AS cnt FROM videos
                        WHERE status = 'SELECTED'
                          AND matched_keywords @> %s::jsonb
                          AND created_at >= NOW() - INTERVAL '7 days'
                        """,
                        (json.dumps([{"term": str(r["keyword"])}]),),
                    )
                    cnt_row = cur.fetchone()
                    sel_7d = int((cnt_row or {}).get("cnt") or 0)
                    velocity_ratio = (sel_7d / 7.0) / max(1, tdc)
                    if velocity_ratio > 2.5:
                        reason = f"velocity_ratio={velocity_ratio:.2f} (sel_7d={sel_7d}, target_daily={tdc})"
                        cur.execute(
                            """
                            UPDATE relevance_keywords
                            SET priority_type = 'primary',
                                notes = COALESCE(notes || ' | ', '') || %s
                            WHERE id = %s
                            """,
                            (f"Auto-promoted to primary on {datetime.now(timezone.utc).date()} ({reason})", kid),
                        )
                        cur.execute(
                            """
                            INSERT INTO keyword_changes_log (keyword_id, keyword, action, from_priority, to_priority, reason)
                            VALUES (%s, %s, 'promoted', 'secondary', 'primary', %s)
                            """,
                            (kid, str(r["keyword"]), reason),
                        )
                        promoted += 1

                # Demote: low-yield primaries (selections in last 14 days)
                cur.execute(
                    """
                    SELECT id, keyword, target_daily_count
                    FROM relevance_keywords
                    WHERE is_active = TRUE
                      AND priority_type = 'primary'
                      AND target_daily_count > 0
                    """
                )
                primaries = cur.fetchall() or []
                for r in primaries:
                    kid = r["id"]
                    tdc = int(r.get("target_daily_count") or 1)
                    expected = tdc * 14
                    cur.execute(
                        """
                        SELECT COUNT(*) AS cnt FROM videos
                        WHERE status = 'SELECTED'
                          AND matched_keywords @> %s::jsonb
                          AND created_at >= NOW() - INTERVAL '14 days'
                        """,
                        (json.dumps([{"term": str(r["keyword"])}]),),
                    )
                    cnt_row = cur.fetchone()
                    sel_14d = int((cnt_row or {}).get("cnt") or 0)
                    if sel_14d < expected * 0.20:
                        reason = f"selected={sel_14d}, expected_min={int(expected*0.20)} (target_daily={tdc})"
                        cur.execute(
                            """
                            UPDATE relevance_keywords
                            SET priority_type = 'secondary',
                                notes = COALESCE(notes || ' | ', '') || %s
                            WHERE id = %s
                            """,
                            (f"Auto-demoted to secondary on {datetime.now(timezone.utc).date()} ({reason})", kid),
                        )
                        cur.execute(
                            """
                            INSERT INTO keyword_changes_log (keyword_id, keyword, action, from_priority, to_priority, reason)
                            VALUES (%s, %s, 'demoted', 'primary', 'secondary', %s)
                            """,
                            (kid, str(r["keyword"]), reason),
                        )
                        demoted += 1

                # Deactivate stale keywords (not triggered in > 30 days)
                cur.execute(
                    """
                    UPDATE relevance_keywords
                    SET is_active = FALSE,
                        notes = COALESCE(notes || ' | ', '') || %s
                    WHERE is_active = TRUE
                      AND last_triggered_at IS NOT NULL
                      AND last_triggered_at < NOW() - INTERVAL '30 days'
                    RETURNING id, keyword, priority_type
                    """,
                    (f"Auto-deactivated on {datetime.now(timezone.utc).date()} (stale >30d)",),
                )
                stale_rows = cur.fetchall() or []
                deactivated = len(stale_rows)
                for sr in stale_rows:
                    cur.execute(
                        """
                        INSERT INTO keyword_changes_log (keyword_id, keyword, action, from_priority, to_priority, reason)
                        VALUES (%s, %s, 'deactivated', %s, NULL, 'stale >30d')
                        """,
                        (sr["id"], sr["keyword"], sr.get("priority_type")),
                    )

            conn.commit()
        logger.info(
            "promote_demote_keywords: promoted=%d demoted=%d deactivated=%d",
            promoted, demoted, deactivated,
        )
        return {"ok": True, "promoted": promoted, "demoted": demoted, "deactivated": deactivated}
    except Exception as exc:
        logger.exception("promote_demote_keywords failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def mine_ner_candidates() -> Dict[str, Any]:
    """
    D2: Mine recent NER results for frequently-occurring ORG/TECH/MISC entities
    and insert them into candidate_keywords for human review.

    Criteria:
    - label IN ('ORG', 'MISC') with confidence > 0.7
    - created_at within last 14 days
    - frequency > 3
    - not already in relevance_keywords (case-insensitive)
    - not already in candidate_keywords

    Returns count of new candidates inserted.
    """
    inserted = 0
    try:
        with _get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT LOWER(TRIM(text)) AS kw, COUNT(*) AS freq
                    FROM ner_results
                    WHERE label IN ('ORG', 'MISC')
                      AND confidence > 0.7
                      AND created_at > NOW() - INTERVAL '14 days'
                      AND TRIM(text) != ''
                      AND LENGTH(TRIM(text)) >= 3
                    GROUP BY LOWER(TRIM(text))
                    HAVING COUNT(*) > 3
                    ORDER BY freq DESC
                    LIMIT 50
                    """
                )
                rows = cur.fetchall() or []

            entity_freq = {str(r.get("kw") or "").strip(): int(r.get("freq") or 0) for r in rows if r.get("kw")}
            entities = list(entity_freq.keys())

            filtered = _llm_filter_ner_entities(entities)
            if filtered is None:
                logger.warning("mine_ner_candidates: LLM unavailable, skipping (no unfiltered fallback)")
                return {"ok": True, "inserted": 0, "skipped": "llm_unavailable"}

            with conn.cursor() as cur:
                for kw in filtered:
                    kw = kw.strip().lower()
                    if not kw:
                        continue
                    cur.execute(
                        "SELECT 1 FROM relevance_keywords WHERE LOWER(keyword) = %s LIMIT 1",
                        (kw,),
                    )
                    if cur.fetchone():
                        continue
                    freq = entity_freq.get(kw, 1)
                    cur.execute(
                        """
                        INSERT INTO candidate_keywords (keyword, source, frequency)
                        VALUES (%s, 'ner_entities', %s)
                        ON CONFLICT DO NOTHING
                        """,
                        (kw, freq),
                    )
                    if cur.rowcount and cur.rowcount > 0:
                        inserted += 1
            conn.commit()
        logger.info("mine_ner_candidates: inserted %d new candidates", inserted)
        return {"ok": True, "inserted": inserted}
    except Exception as exc:
        logger.exception("mine_ner_candidates failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def mine_topic_candidates() -> Dict[str, Any]:
    """
    D3: Mine recent video titles for AI-focused keyword candidates using LLM generation.

    Approach:
    - Fetch titles from SELECTED videos in last 14 days (max 500)
    - Send titles to LLM which generates clean, reusable AI-focused search keywords
    - Insert generated keywords into candidate_keywords for human review

    Falls back to 0 inserts if LLM is unavailable.

    Returns count of new candidates inserted.
    """
    inserted = 0
    try:
        with _get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT title FROM videos
                    WHERE status = 'SELECTED'
                      AND created_at > NOW() - INTERVAL '2 days'
                      AND title IS NOT NULL
                    ORDER BY created_at DESC
                    LIMIT 500
                    """
                )
                rows = cur.fetchall() or []

            titles = [str(r.get("title") or "").strip() for r in rows if r.get("title")]
            if not titles:
                logger.info("mine_topic_candidates: no video titles found")
                return {"ok": True, "inserted": 0}

            generated = _llm_generate_keywords_from_titles(titles[:100])
            if generated is None:
                logger.warning("mine_topic_candidates: LLM unavailable, skipping (no unfiltered fallback)")
                return {"ok": True, "inserted": 0, "skipped": "llm_unavailable"}

            with conn.cursor() as cur:
                for kw in generated:
                    kw = kw.strip().lower()
                    if not kw or len(kw) < 3:
                        continue
                    cur.execute(
                        "SELECT 1 FROM relevance_keywords WHERE LOWER(keyword) = %s LIMIT 1",
                        (kw,),
                    )
                    if cur.fetchone():
                        continue
                    cur.execute(
                        """
                        INSERT INTO candidate_keywords (keyword, source, frequency)
                        VALUES (%s, 'topic_titles', 1)
                        ON CONFLICT DO NOTHING
                        """,
                        (kw,),
                    )
                    if cur.rowcount and cur.rowcount > 0:
                        inserted += 1

            conn.commit()
        logger.info("mine_topic_candidates: inserted %d new candidates", inserted)
        return {"ok": True, "inserted": inserted}
    except Exception as exc:
        logger.exception("mine_topic_candidates failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def _load_ner_filter_prompt() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.abspath(os.path.join(here, "..", "..", "prompts", "ner_entity_filter_prompt.txt"))
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _llm_filter_ner_entities(entities: List[str]) -> Optional[List[str]]:
    """
    Filter a list of NER entity strings down to only AI-relevant ones.
    Returns None if the LLM is unavailable.
    """
    try:
        from src.settings_provider import get_secret as _get_secret, get_setting_value as _get_setting_value  # type: ignore
        api_key = (_get_secret("OPENROUTER_API_KEY") or "").strip()
    except Exception:
        api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
        _get_setting_value = lambda k: None
    if not api_key:
        logger.warning("_llm_filter_ner_entities: OPENROUTER_API_KEY not set — skipping NER filter")
        return None
    if not entities:
        return []

    try:
        prompt_template = _load_ner_filter_prompt()
    except FileNotFoundError as exc:
        logger.warning("_llm_filter_ner_entities: prompt file missing: %s", exc)
        return None

    entities_block = "\n".join(f"- {e}" for e in entities)
    prompt = prompt_template.replace("{entities}", entities_block)

    try:
        import httpx  # type: ignore
        import time as _time
        try:
            from src.llm_usage_tracker import track_llm_usage, extract_usage
        except Exception:
            track_llm_usage = lambda **kwargs: None
            extract_usage = lambda resp_json: {}
        model = _get_setting_value("OPENROUTER_MODEL") or os.getenv("OPENROUTER_MODEL", "google/gemini-2.5-flash")
        t0 = _time.time()
        resp = httpx.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 300,
                "temperature": 0,
            },
            timeout=30.0,
        )
        elapsed_ms = int((_time.time() - t0) * 1000)
        if resp.status_code != 200:
            track_llm_usage(module="keyword_performance_cron", step_label="filter_ner_entities", model=model,
                            http_status=resp.status_code, latency_ms=elapsed_ms, error=f"HTTP {resp.status_code}")
        resp.raise_for_status()
        resp_data = resp.json()
        track_llm_usage(module="keyword_performance_cron", step_label="filter_ner_entities", model=model,
                        http_status=resp.status_code, latency_ms=elapsed_ms, **extract_usage(resp_data))
        content = resp_data["choices"][0]["message"]["content"].strip().lower()

        if content == "none":
            logger.info("_llm_filter_ner_entities: LLM kept 0/%d entities", len(entities))
            return []

        kept = [e.strip() for e in content.split(",") if e.strip() and len(e.strip()) >= 2]
        logger.info("_llm_filter_ner_entities: %d/%d entities kept by LLM", len(kept), len(entities))
        return kept

    except Exception as exc:
        logger.warning("_llm_filter_ner_entities: LLM call failed (%s)", exc)
        return None


def _load_keyword_generation_prompt() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.abspath(os.path.join(here, "..", "..", "prompts", "keyword_generation_prompt.txt"))
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _llm_generate_keywords_from_titles(
    topic_titles: List[str],
) -> Optional[List[str]]:
    """
    Send topic titles to an LLM and receive back a list of clean, reusable
    AI-focused YouTube search keywords. Returns None if the LLM is unavailable.
    """
    try:
        from src.settings_provider import get_secret as _get_secret, get_setting_value as _get_setting_value  # type: ignore
        api_key = (_get_secret("OPENROUTER_API_KEY") or "").strip()
    except Exception:
        api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
        _get_setting_value = lambda k: None
    if not api_key:
        logger.warning("_llm_generate_keywords_from_titles: OPENROUTER_API_KEY not set — skipping keyword generation")
        return None
    if not topic_titles:
        return []

    try:
        prompt_template = _load_keyword_generation_prompt()
    except FileNotFoundError as exc:
        logger.warning("_llm_generate_keywords_from_titles: prompt file missing: %s", exc)
        return None

    titles_block = "\n".join(f"- {t}" for t in topic_titles)
    prompt = prompt_template.replace("{titles}", titles_block)

    try:
        import httpx  # type: ignore
        import time as _time
        try:
            from src.llm_usage_tracker import track_llm_usage, extract_usage
        except Exception:
            track_llm_usage = lambda **kwargs: None
            extract_usage = lambda resp_json: {}
        model = _get_setting_value("OPENROUTER_MODEL") or os.getenv("OPENROUTER_MODEL", "google/gemini-2.5-flash")
        t0 = _time.time()
        resp = httpx.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 300,
                "temperature": 0,
            },
            timeout=30.0,
        )
        elapsed_ms = int((_time.time() - t0) * 1000)
        if resp.status_code != 200:
            track_llm_usage(module="keyword_performance_cron", step_label="generate_keywords", model=model,
                            http_status=resp.status_code, latency_ms=elapsed_ms, error=f"HTTP {resp.status_code}")
        resp.raise_for_status()
        resp_data = resp.json()
        track_llm_usage(module="keyword_performance_cron", step_label="generate_keywords", model=model,
                        http_status=resp.status_code, latency_ms=elapsed_ms, **extract_usage(resp_data))
        content = resp_data["choices"][0]["message"]["content"].strip().lower()

        if content == "none":
            logger.info("_llm_generate_keywords_from_titles: LLM returned no keywords from %d titles", len(topic_titles))
            return []

        keywords = [kw.strip() for kw in content.split(",") if kw.strip() and len(kw.strip()) >= 3]
        logger.info("_llm_generate_keywords_from_titles: generated %d keywords from %d titles", len(keywords), len(topic_titles))
        return keywords

    except Exception as exc:
        logger.warning("_llm_generate_keywords_from_titles: LLM call failed (%s)", exc)
        return None


def mine_topic_title_keywords() -> Dict[str, Any]:
    """
    T4-4: Topic → keyword generation pipeline.

    Sends recent topics.title values (last 21 days) directly to an LLM which
    generates clean, reusable AI-focused YouTube search keywords from them.
    Inserts the results into candidate_keywords for human review.

    Falls back to 0 inserts (not unfiltered output) if the LLM is unavailable.

    Returns count of new candidates inserted.
    """
    inserted = 0
    try:
        with _get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT DISTINCT title
                    FROM topics
                    WHERE source = 'youtube'
                      AND created_at > NOW() - INTERVAL '2 days'
                      AND title IS NOT NULL
                      AND TRIM(title) != ''
                    ORDER BY title
                    LIMIT 1000
                    """
                )
                rows = cur.fetchall() or []

            topic_titles = [str(r.get("title") or "").strip() for r in rows if r.get("title")]
            if not topic_titles:
                logger.info("mine_topic_title_keywords: no topic titles found")
                return {"ok": True, "inserted": 0, "topics_checked": 0}

            # Send up to 100 titles to the LLM for keyword generation
            generated = _llm_generate_keywords_from_titles(topic_titles[:100])
            if generated is None:
                logger.warning("mine_topic_title_keywords: LLM unavailable, skipping (no unfiltered fallback)")
                return {"ok": True, "inserted": 0, "topics_checked": len(topic_titles), "skipped": "llm_unavailable"}

            with conn.cursor() as cur:
                for kw in generated:
                    kw = kw.strip().lower()
                    if not kw or len(kw) < 3:
                        continue
                    cur.execute(
                        "SELECT 1 FROM relevance_keywords WHERE LOWER(keyword) = %s LIMIT 1",
                        (kw,),
                    )
                    if cur.fetchone():
                        continue
                    cur.execute(
                        """
                        INSERT INTO candidate_keywords (keyword, source, frequency)
                        VALUES (%s, 'topic_titles_structured', 1)
                        ON CONFLICT DO NOTHING
                        """,
                        (kw,),
                    )
                    if cur.rowcount and cur.rowcount > 0:
                        inserted += 1

            conn.commit()
        logger.info("mine_topic_title_keywords: inserted %d new candidates from %d topic titles", inserted, len(topic_titles))
        return {"ok": True, "inserted": inserted, "topics_checked": len(topic_titles)}
    except Exception as exc:
        logger.exception("mine_topic_title_keywords failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def refresh_source_diversity_flags() -> Dict[str, Any]:
    """
    T3-10 + T4-6: Refresh source-diversity columns on topics.

    For each distinct topic title, count how many distinct channels have
    contributed a video containing that topic. Then update:
      - single_source_claim = (count == 1)
      - source_channel_count = count

    Runs weekly. Idempotent — safe to re-run.
    Returns a summary dict.
    """
    updated = 0
    try:
        with _get_conn() as conn:
            with conn.cursor() as cur:
                # Compute per-title channel diversity from the current data
                cur.execute(
                    """
                    WITH title_diversity AS (
                        SELECT
                            t.title,
                            COUNT(DISTINCT COALESCE(c.yt_channel_id, v.channel_id)) AS ch_count
                        FROM topics t
                        JOIN videos v ON v.yt_video_id = t.source_id
                        LEFT JOIN channels c ON c.yt_channel_id = v.channel_id
                        WHERE t.source = 'youtube'
                          AND t.title IS NOT NULL AND TRIM(t.title) != ''
                        GROUP BY t.title
                    )
                    UPDATE topics t
                    SET
                        source_channel_count = td.ch_count,
                        single_source_claim  = (td.ch_count = 1),
                        updated_at = NOW()
                    FROM title_diversity td
                    WHERE t.title = td.title
                      AND (t.source_channel_count IS DISTINCT FROM td.ch_count
                        OR t.single_source_claim IS DISTINCT FROM (td.ch_count = 1))
                    """
                )
                updated = cur.rowcount or 0
            conn.commit()
        logger.info("refresh_source_diversity_flags: updated %d topic rows", updated)
        return {"ok": True, "updated": updated}
    except Exception as exc:
        logger.exception("refresh_source_diversity_flags failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def check_keyword_concentration() -> Dict[str, Any]:
    """
    T4-7: Keyword concentration alert (echo chamber detection).

    Checks the past 7 days of SELECTED videos. If any single keyword
    accounts for > KEYWORD_CONCENTRATION_ALERT_PCT (default 60%) of all
    selected videos in that window, log a warning and return an alert list.

    Returns a summary dict with any concentrated keywords.
    """
    try:
        alert_pct = float(os.getenv("KEYWORD_CONCENTRATION_ALERT_PCT", "60")) / 100.0
    except Exception:
        alert_pct = 0.60

    alerts: List[Dict[str, Any]] = []
    try:
        with _get_conn() as conn:
            with conn.cursor() as cur:
                # Total selected videos in last 7 days
                cur.execute(
                    """
                    SELECT COUNT(*) AS total FROM videos
                    WHERE status = 'SELECTED'
                      AND created_at >= NOW() - INTERVAL '7 days'
                      AND matched_keywords IS NOT NULL
                      AND matched_keywords != '[]'::jsonb
                    """
                )
                row = cur.fetchone()
                total = int((row or {}).get("total") or 0)
                if total == 0:
                    return {"ok": True, "alerts": [], "total_selected": 0}

                # Per-keyword counts (unnest matched_keywords JSONB array)
                cur.execute(
                    """
                    SELECT kw_entry ->> 'term' AS term, COUNT(*) AS cnt
                    FROM videos,
                         jsonb_array_elements(matched_keywords) AS kw_entry
                    WHERE status = 'SELECTED'
                      AND created_at >= NOW() - INTERVAL '7 days'
                      AND matched_keywords IS NOT NULL
                      AND matched_keywords != '[]'::jsonb
                    GROUP BY term
                    ORDER BY cnt DESC
                    LIMIT 20
                    """
                )
                rows = cur.fetchall() or []
                for r in rows:
                    term = str(r.get("term") or "").strip()
                    cnt = int(r.get("cnt") or 0)
                    if not term or cnt == 0:
                        continue
                    pct = cnt / total
                    if pct > alert_pct:
                        alerts.append({"term": term, "count": cnt, "pct": round(pct * 100, 1)})
                        logger.warning(
                            "Keyword concentration alert: term=%r accounts for %.1f%% of weekly selections (%d/%d)",
                            term, pct * 100, cnt, total,
                        )

        return {"ok": True, "alerts": alerts, "total_selected": total}
    except Exception as exc:
        logger.exception("check_keyword_concentration failed: %s", exc)
        return {"ok": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# T4-5: Trending keyword detection via RapidAPI
# ---------------------------------------------------------------------------

_COUNTER_NARRATIVE_TEMPLATES = [
    "{keyword} criticism",
    "{keyword} limitations",
    "{keyword} risks",
    "{keyword} skepticism",
    "against {keyword}",
]

_AI_TREND_SEEDS = [
    "AI research 2025",
    "machine learning breakthroughs",
    "large language model",
    "AI safety concerns",
    "generative AI trends",
]


def fetch_trending_keyword_candidates() -> Dict[str, Any]:
    """
    T4-5: Detect trending AI-related search terms via RapidAPI YouTube search
    and add them to candidate_keywords with source='trending_detection'.

    Uses the RapidAPI /search endpoint with trend-seed queries to surface
    frequently recurring terms in titles, then adds novel ones as candidates.
    Gated by ENABLE_TRENDING_KEYWORD_DETECTION (default False).
    """
    enabled = os.getenv("ENABLE_TRENDING_KEYWORD_DETECTION", "0").strip().lower() in {
        "1", "true", "yes", "on"
    }
    if not enabled:
        logger.info("fetch_trending_keyword_candidates: disabled (set ENABLE_TRENDING_KEYWORD_DETECTION=1)")
        return {"ok": True, "disabled": True}

    inserted = 0
    try:
        with _get_conn() as conn:
            # Load existing keywords + candidates to avoid duplication
            with conn.cursor() as cur:
                cur.execute("SELECT LOWER(keyword) AS kw FROM relevance_keywords")
                existing = {r["kw"] for r in (cur.fetchall() or [])}
                cur.execute("SELECT LOWER(keyword) AS kw FROM candidate_keywords WHERE reviewed = FALSE")
                existing |= {r["kw"] for r in (cur.fetchall() or [])}

            # Fetch trending video titles from RapidAPI for each seed query
            from src.services.rapidapi_search_client import _call_rapidapi_search  # type: ignore
            candidate_terms: Dict[str, int] = {}
            for seed in _AI_TREND_SEEDS:
                try:
                    results = _call_rapidapi_search(seed, max_results=20) or []
                    for item in results:
                        title = str(item.get("title") or "").lower()
                        # Extract 2-3 word noun phrases from title
                        words = re.findall(r"\b[a-z][a-z\d\-]+\b", title)
                        for n in (2, 3):
                            for i in range(len(words) - n + 1):
                                phrase = " ".join(words[i: i + n])
                                if phrase not in existing:
                                    candidate_terms[phrase] = candidate_terms.get(phrase, 0) + 1
                except Exception as exc:
                    logger.debug("fetch_trending_keyword_candidates: seed '%s' failed: %s", seed, exc)

            # Insert top candidates (frequency ≥ 3) not already known
            with conn.cursor() as cur:
                for phrase, freq in sorted(candidate_terms.items(), key=lambda x: -x[1]):
                    if freq < 3:
                        continue
                    try:
                        cur.execute(
                            """
                            INSERT INTO candidate_keywords (keyword, source, frequency, reviewed)
                            VALUES (%s, 'trending_detection', %s, FALSE)
                            ON CONFLICT DO NOTHING
                            """,
                            (phrase, freq),
                        )
                        inserted += 1
                    except Exception:
                        pass
            conn.commit()
        logger.info("fetch_trending_keyword_candidates: inserted %d trending candidates", inserted)
        return {"ok": True, "inserted": inserted}
    except Exception as exc:
        logger.exception("fetch_trending_keyword_candidates failed: %s", exc)
        return {"ok": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# T4-8: Counter-narrative keyword injection
# ---------------------------------------------------------------------------

def inject_counter_narrative_keywords() -> Dict[str, Any]:
    """
    T4-8 / Audit §9: For each active primary keyword, generate counter-narrative
    search variants (e.g., "LLM limitations", "AI hype criticism") and insert
    them as contextual candidate keywords for human review.

    This breaks echo-chamber reinforcement by ensuring opposing viewpoints are
    periodically sampled. Gated by ENABLE_COUNTER_NARRATIVE_INJECTION (default False).
    """
    enabled = os.getenv("ENABLE_COUNTER_NARRATIVE_INJECTION", "0").strip().lower() in {
        "1", "true", "yes", "on"
    }
    if not enabled:
        logger.info("inject_counter_narrative_keywords: disabled (set ENABLE_COUNTER_NARRATIVE_INJECTION=1)")
        return {"ok": True, "disabled": True}

    inserted = 0
    try:
        with _get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT keyword FROM relevance_keywords
                    WHERE is_active = TRUE AND priority_type = 'primary'
                    ORDER BY weight DESC LIMIT 20
                    """
                )
                primaries = [r["keyword"] for r in (cur.fetchall() or [])]

                # Load existing candidates to skip duplicates
                cur.execute("SELECT LOWER(keyword) AS kw FROM candidate_keywords")
                existing_candidates = {r["kw"] for r in (cur.fetchall() or [])}
                cur.execute("SELECT LOWER(keyword) AS kw FROM relevance_keywords")
                existing_candidates |= {r["kw"] for r in (cur.fetchall() or [])}

            with conn.cursor() as cur:
                for kw in primaries:
                    for tmpl in _COUNTER_NARRATIVE_TEMPLATES:
                        phrase = tmpl.format(keyword=kw).strip()
                        if phrase.lower() in existing_candidates:
                            continue
                        try:
                            cur.execute(
                                """
                                INSERT INTO candidate_keywords (keyword, source, frequency, reviewed, notes)
                                VALUES (%s, 'counter_narrative', 1, FALSE, %s)
                                ON CONFLICT DO NOTHING
                                """,
                                (phrase, f"Counter-narrative variant of primary keyword: {kw}"),
                            )
                            inserted += 1
                            existing_candidates.add(phrase.lower())
                        except Exception:
                            pass
            conn.commit()
        logger.info("inject_counter_narrative_keywords: inserted %d counter-narrative candidates", inserted)
        return {"ok": True, "inserted": inserted}
    except Exception as exc:
        logger.exception("inject_counter_narrative_keywords failed: %s", exc)
        return {"ok": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# T4-9: New channel seeding (zero-overlap discovery)
# ---------------------------------------------------------------------------

def seed_zero_overlap_channels() -> Dict[str, Any]:
    """
    T4-9 / Audit §9: Inject 2–3 RapidAPI channel searches per week using
    seed queries designed to surface channels with zero overlap with current
    subscriptions. Discovered channels are upserted into the DB.

    Gated by ENABLE_CHANNEL_SEEDING (default False).
    """
    enabled = os.getenv("ENABLE_CHANNEL_SEEDING", "0").strip().lower() in {
        "1", "true", "yes", "on"
    }
    if not enabled:
        logger.info("seed_zero_overlap_channels: disabled (set ENABLE_CHANNEL_SEEDING=1)")
        return {"ok": True, "disabled": True}

    seed_queries = [
        "AI research independent creator",
        "machine learning tutorials new channel",
        "generative AI explainer",
    ]

    discovered = 0
    try:
        with _get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT yt_channel_id FROM channels")
                existing_ids = {r["yt_channel_id"] for r in (cur.fetchall() or [])}

            try:
                import httpx  # type: ignore
                api_key = os.getenv("RAPID_API_KEY") or os.getenv("RAPIDAPI_KEY")
                host = os.getenv("RAPIDAPI_HOST", "yt-api.p.rapidapi.com")
                headers = {"X-RapidAPI-Key": api_key or "", "X-RapidAPI-Host": host}
            except Exception as exc:
                logger.debug("seed_zero_overlap_channels: httpx unavailable: %s", exc)
                return {"ok": False, "error": "httpx not available"}

            for q in seed_queries:
                try:
                    url = f"https://{host}/search"
                    params = {"query": q, "type": "channel", "sort_by": "relevance", "hl": "en", "gl": "US"}
                    with httpx.Client(timeout=15.0) as client:
                        resp = client.get(url, headers=headers, params=params)
                    if resp.status_code != 200:
                        continue
                    data = resp.json()
                    items = data.get("data") or data.get("items") or []
                    with conn.cursor() as cur:
                        for item in items[:3]:
                            cid = (
                                item.get("channelId")
                                or item.get("id")
                                or (item.get("channel") or {}).get("channelId")
                                or ""
                            ).strip()
                            name = (item.get("title") or item.get("channelTitle") or "").strip()
                            if not cid or cid in existing_ids:
                                continue
                            try:
                                cur.execute(
                                    """
                                    INSERT INTO channels (yt_channel_id, name, is_subscribed, notes)
                                    VALUES (%s, %s, FALSE, 'Seeded via zero-overlap channel discovery (T4-9)')
                                    ON CONFLICT (yt_channel_id) DO NOTHING
                                    """,
                                    (cid, name or None),
                                )
                                existing_ids.add(cid)
                                discovered += 1
                                logger.info("seed_zero_overlap_channels: new channel %s ('%s')", cid, name)
                            except Exception:
                                pass
                    conn.commit()
                except Exception as exc:
                    logger.debug("seed_zero_overlap_channels: query '%s' error: %s", q, exc)

        return {"ok": True, "new_channels": discovered}
    except Exception as exc:
        logger.exception("seed_zero_overlap_channels failed: %s", exc)
        return {"ok": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# T5-13: Per-user channel affinity scoring
# ---------------------------------------------------------------------------

def refresh_user_channel_affinity() -> Dict[str, Any]:
    """
    T5-13: Update per-user channel affinity scores from watch/skip patterns.

    For each user, counts how many times their profile's tracked_entities appear
    in selected vs. skipped video channels over the last 30 days, and stores the
    affinity as a JSONB entry in ai_pis_user_profiles.progress_graph under the
    key 'channel_affinity'.

    This is a lightweight heuristic — it uses the existing selected/skip video
    data from the videos table to compute a per-channel affinity score per user.

    Controlled by ENABLE_USER_CHANNEL_AFFINITY (default off).
    """
    enabled = os.getenv("ENABLE_USER_CHANNEL_AFFINITY", "0").strip().lower() in {
        "1", "true", "yes", "on"
    }
    if not enabled:
        logger.debug("refresh_user_channel_affinity: disabled")
        return {"ok": True, "disabled": True}

    updated = 0
    try:
        from psycopg.rows import dict_row  # type: ignore

        with _get_conn() as conn:
            # Load all users with AI PIS profiles
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT user_id::text, progress_graph
                    FROM ai_pis_user_profiles
                    LIMIT 200
                    """
                )
                profiles = list(cur.fetchall() or [])

            for profile in profiles:
                user_id = str(profile["user_id"])
                progress_graph = dict(profile.get("progress_graph") or {})

                try:
                    # Count channel selections by this user's watched videos
                    # We use videos that have been SELECTED in the last 30 days
                    with conn.cursor(row_factory=dict_row) as cur:
                        cur.execute(
                            """
                            SELECT
                                v.yt_channel_id,
                                c.name AS channel_name,
                                COUNT(*) FILTER (WHERE v.status::text = 'SELECTED') AS selected_count,
                                COUNT(*) FILTER (WHERE v.status::text = 'SKIPPED') AS skipped_count
                            FROM videos v
                            LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                            WHERE v.status::text IN ('SELECTED', 'SKIPPED')
                              AND v.updated_at >= NOW() - INTERVAL '30 days'
                            GROUP BY v.yt_channel_id, c.name
                            HAVING COUNT(*) >= 3
                            ORDER BY selected_count DESC
                            LIMIT 30
                            """
                        )
                        rows = list(cur.fetchall() or [])

                    if not rows:
                        continue

                    affinity: Dict[str, Any] = {}
                    for row in rows:
                        cid = str(row["yt_channel_id"] or "")
                        if not cid:
                            continue
                        sel = int(row.get("selected_count") or 0)
                        skp = int(row.get("skipped_count") or 0)
                        total = sel + skp
                        score = round(sel / total, 2) if total > 0 else 0.0
                        affinity[cid] = {
                            "name": str(row.get("channel_name") or ""),
                            "affinity_score": score,
                            "selected": sel,
                            "skipped": skp,
                        }

                    # Store in progress_graph under 'channel_affinity'
                    progress_graph["channel_affinity"] = affinity
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            UPDATE ai_pis_user_profiles
                            SET progress_graph = %s::jsonb, updated_at = NOW()
                            WHERE user_id = %s
                            """,
                            (json.dumps(progress_graph), user_id),
                        )
                    conn.commit()
                    updated += 1

                except Exception as exc:
                    logger.debug("refresh_user_channel_affinity: user=%s error: %s", user_id, exc)
                    try:
                        conn.rollback()
                    except Exception:
                        pass

        logger.info("refresh_user_channel_affinity: updated affinity for %d users", updated)
        return {"ok": True, "users_updated": updated}
    except Exception as exc:
        logger.exception("refresh_user_channel_affinity failed: %s", exc)
        return {"ok": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# T5-14: Priority channel list per user (from known_competitors + interests)
# ---------------------------------------------------------------------------

def refresh_user_priority_channels() -> Dict[str, Any]:
    """
    T5-14: Build a per-user priority channel list from their AI PIS profile.

    Maps known_competitors and interests in the user's profile to actual YouTube
    channels stored in the channels table (by name ILIKE match). Stores the
    resulting channel list in ai_pis_user_profiles.progress_graph under
    'priority_channels' key.

    Controlled by ENABLE_USER_PRIORITY_CHANNELS (default off).
    """
    enabled = os.getenv("ENABLE_USER_PRIORITY_CHANNELS", "0").strip().lower() in {
        "1", "true", "yes", "on"
    }
    if not enabled:
        logger.debug("refresh_user_priority_channels: disabled")
        return {"ok": True, "disabled": True}

    updated = 0
    try:
        from psycopg.rows import dict_row  # type: ignore

        with _get_conn() as conn:
            # Load all users with AI PIS profiles
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT
                        user_id::text,
                        known_competitors,
                        interests,
                        tracked_entities,
                        progress_graph
                    FROM ai_pis_user_profiles
                    LIMIT 200
                    """
                )
                profiles = list(cur.fetchall() or [])

            for profile in profiles:
                user_id = str(profile["user_id"])
                progress_graph = dict(profile.get("progress_graph") or {})
                competitors = list(profile.get("known_competitors") or [])
                interests = list(profile.get("interests") or [])
                entities = list(profile.get("tracked_entities") or [])

                search_terms = list(dict.fromkeys(competitors + entities + interests))[:15]
                if not search_terms:
                    continue

                try:
                    # Find channels whose name matches any of the user's profile terms
                    ilike_conditions = " OR ".join(["c.name ILIKE %s"] * len(search_terms))
                    ilike_params = [f"%{t}%" for t in search_terms]

                    with conn.cursor(row_factory=dict_row) as cur:
                        cur.execute(
                            f"""
                            SELECT
                                c.yt_channel_id,
                                c.name,
                                c.trust_tag,
                                cs.total_score
                            FROM channels c
                            LEFT JOIN channel_scores cs ON cs.yt_channel_id = c.yt_channel_id
                            WHERE {ilike_conditions}
                            ORDER BY COALESCE(cs.total_score, 0) DESC
                            LIMIT 20
                            """,
                            ilike_params,
                        )
                        matched_channels = list(cur.fetchall() or [])

                    if not matched_channels:
                        continue

                    priority_channels = [
                        {
                            "yt_channel_id": str(ch["yt_channel_id"]),
                            "name": str(ch.get("name") or ""),
                            "trust_tag": str(ch.get("trust_tag") or ""),
                            "total_score": ch.get("total_score"),
                        }
                        for ch in matched_channels
                    ]

                    progress_graph["priority_channels"] = priority_channels
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            UPDATE ai_pis_user_profiles
                            SET progress_graph = %s::jsonb, updated_at = NOW()
                            WHERE user_id = %s
                            """,
                            (json.dumps(progress_graph), user_id),
                        )
                    conn.commit()
                    updated += 1

                except Exception as exc:
                    logger.debug("refresh_user_priority_channels: user=%s error: %s", user_id, exc)
                    try:
                        conn.rollback()
                    except Exception:
                        pass

        logger.info("refresh_user_priority_channels: updated priority channels for %d users", updated)
        return {"ok": True, "users_updated": updated}
    except Exception as exc:
        logger.exception("refresh_user_priority_channels failed: %s", exc)
        return {"ok": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# Weekly entrypoint
# ---------------------------------------------------------------------------

def run_keyword_performance_weekly() -> Dict[str, Any]:
    """
    Entry point for the weekly keyword performance job.
    Runs all maintenance functions sequentially.
    Controlled by ENABLE_KEYWORD_PERFORMANCE_CRON (default True).
    """
    try:
        from src.settings_provider import get_bool as _get_bool  # type: ignore
        enabled = _get_bool("ENABLE_KEYWORD_PERFORMANCE_CRON", True)
    except Exception:
        enabled = os.getenv("ENABLE_KEYWORD_PERFORMANCE_CRON", "1").strip().lower() in {"1", "true", "yes", "on"}

    if not enabled:
        logger.info("run_keyword_performance_weekly: disabled via ENABLE_KEYWORD_PERFORMANCE_CRON")
        return {"ok": True, "skipped": True, "reason": "disabled"}

    logger.info("run_keyword_performance_weekly: starting")
    results: Dict[str, Any] = {}

    results["promote_demote"] = promote_demote_keywords()
    results["ner_candidates"] = mine_ner_candidates()
    results["source_diversity"] = refresh_source_diversity_flags()
    results["keyword_concentration"] = check_keyword_concentration()
    results["trending_candidates"] = fetch_trending_keyword_candidates()
    results["counter_narrative"] = inject_counter_narrative_keywords()
    results["channel_seeding"] = seed_zero_overlap_channels()
    results["user_channel_affinity"] = refresh_user_channel_affinity()
    results["user_priority_channels"] = refresh_user_priority_channels()

    all_ok = all(r.get("ok") for r in results.values() if isinstance(r, dict))
    logger.info("run_keyword_performance_weekly: done ok=%s", all_ok)
    return {"ok": all_ok, "results": results}


def run_keyword_mining_daily() -> Dict[str, Any]:
    """
    Entry point for the daily keyword mining job.

    Runs LLM-based keyword generation from fresh topic titles and video titles
    (last 2 days). Separate from the weekly performance job so that the daily
    volume of 1000+ new topics is fully covered over time without large batches.

    Controlled by ENABLE_KEYWORD_PERFORMANCE_CRON (default True).
    """
    try:
        from src.settings_provider import get_bool as _get_bool  # type: ignore
        enabled = _get_bool("ENABLE_KEYWORD_PERFORMANCE_CRON", True)
    except Exception:
        enabled = os.getenv("ENABLE_KEYWORD_PERFORMANCE_CRON", "1").strip().lower() in {"1", "true", "yes", "on"}

    if not enabled:
        logger.info("run_keyword_mining_daily: disabled via ENABLE_KEYWORD_PERFORMANCE_CRON")
        return {"ok": True, "skipped": True, "reason": "disabled"}

    logger.info("run_keyword_mining_daily: starting")
    results: Dict[str, Any] = {}

    results["topic_title_keywords"] = mine_topic_title_keywords()
    results["topic_candidates"] = mine_topic_candidates()

    all_ok = all(r.get("ok") for r in results.values() if isinstance(r, dict))
    logger.info("run_keyword_mining_daily: done ok=%s", all_ok)
    return {"ok": all_ok, "results": results}
