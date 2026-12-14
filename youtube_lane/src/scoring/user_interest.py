"""
User Interest Matcher — Scores how well a video matches platform user interests.

Loads interests from ai_pis_user_profiles (goals, interests, tracked_entities,
known_competitors) and scores video title+description against them.

Uses simple keyword overlap with fuzzy matching.
No LLM call needed — fast and free.

Related tables:
  - ai_pis_user_profiles (migration 096)
  - user_monitors (migration 150) — watch_query, keyword_sets
  - personas (migration 141) — predefined user personas
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("yt.scoring.user_interest")

# Cache: aggregated interests across all users (refreshed per job run)
_cached_interests: Optional[Tuple[Set[str], float]] = None  # (interests_set, timestamp)
_CACHE_TTL = 3600  # 1 hour


# ---------------------------------------------------------------------------
# Load interests from DB
# ---------------------------------------------------------------------------

def _get_db_connection():
    """Get a connection from the shared pool."""
    try:
        from src.db_pool import _get_bg_pool
        return _get_bg_pool().getconn()
    except Exception:
        return None


def _return_db_connection(conn):
    """Return connection to pool."""
    try:
        from src.db_pool import _get_bg_pool
        _get_bg_pool().putconn(conn)
    except Exception:
        pass


def load_all_user_interests() -> Set[str]:
    """
    Aggregate interests from all user profiles + monitors.

    Sources:
      1. ai_pis_user_profiles.interests (JSONB array)
      2. ai_pis_user_profiles.goals (JSONB array)
      3. ai_pis_user_profiles.tracked_entities (JSONB array)
      4. ai_pis_user_profiles.known_competitors (JSONB array)
      5. ai_pis_user_profiles.role + industry (text)
      6. user_monitors.watch_query (text)
      7. user_monitors.keyword_sets (JSONB)

    Returns:
        Set of lowercase interest strings
    """
    interests: Set[str] = set()
    conn = _get_db_connection()
    if not conn:
        logger.warning("user_interest: cannot connect to DB, returning empty interests")
        return interests

    try:
        from psycopg.rows import dict_row
        with conn.cursor(row_factory=dict_row) as cur:
            # 1. User profiles
            try:
                cur.execute("""
                    SELECT role, industry, goals, interests, tracked_entities, known_competitors
                    FROM ai_pis_user_profiles
                """)
                for row in (cur.fetchall() or []):
                    # Text fields
                    for field in ("role", "industry"):
                        val = row.get(field)
                        if val and isinstance(val, str) and val.strip():
                            interests.add(val.strip().lower())

                    # JSONB array fields
                    for field in ("goals", "interests", "tracked_entities", "known_competitors"):
                        val = row.get(field)
                        if isinstance(val, list):
                            for item in val:
                                if isinstance(item, str) and item.strip():
                                    interests.add(item.strip().lower())
                        elif isinstance(val, str):
                            # Sometimes stored as JSON string
                            try:
                                import json
                                parsed = json.loads(val)
                                if isinstance(parsed, list):
                                    for item in parsed:
                                        if isinstance(item, str) and item.strip():
                                            interests.add(item.strip().lower())
                            except Exception:
                                if val.strip():
                                    interests.add(val.strip().lower())
            except Exception as e:
                logger.debug("user_interest: failed to load profiles: %s", e)

            # 2. User monitors
            try:
                cur.execute("""
                    SELECT watch_query, keyword_sets
                    FROM user_monitors
                    WHERE is_active = TRUE
                """)
                for row in (cur.fetchall() or []):
                    wq = row.get("watch_query")
                    if wq and isinstance(wq, str) and wq.strip():
                        # Split multi-word queries into individual terms
                        for word in wq.strip().lower().split():
                            if len(word) >= 3:
                                interests.add(word)
                        # Also keep the full query
                        interests.add(wq.strip().lower())

                    ks = row.get("keyword_sets")
                    if isinstance(ks, dict):
                        for key, vals in ks.items():
                            if isinstance(vals, list):
                                for v in vals:
                                    if isinstance(v, str) and v.strip():
                                        interests.add(v.strip().lower())
                    elif isinstance(ks, list):
                        for v in ks:
                            if isinstance(v, str) and v.strip():
                                interests.add(v.strip().lower())
            except Exception as e:
                logger.debug("user_interest: failed to load monitors: %s", e)

            # 3. Personas (predefined interest categories)
            try:
                cur.execute("""
                    SELECT slug, description FROM personas WHERE active = TRUE
                """)
                for row in (cur.fetchall() or []):
                    desc = row.get("description")
                    if desc and isinstance(desc, str):
                        # Extract key terms from persona description
                        for word in desc.lower().split():
                            if len(word) >= 4:
                                interests.add(word)
            except Exception as e:
                logger.debug("user_interest: failed to load personas: %s", e)

    except Exception as e:
        logger.warning("user_interest: DB error loading interests: %s", e)
    finally:
        _return_db_connection(conn)

    # Filter out very short or generic terms
    filtered = {i for i in interests if len(i) >= 3 and i not in {
        "the", "and", "for", "with", "that", "this", "from", "are", "was",
        "has", "have", "will", "can", "not", "but", "all", "their", "what",
    }}

    logger.info("user_interest: loaded %d unique interests from DB", len(filtered))
    return filtered


def get_cached_interests() -> Set[str]:
    """Get interests with TTL cache."""
    global _cached_interests
    import time
    now = time.time()

    if _cached_interests and (now - _cached_interests[1]) < _CACHE_TTL:
        return _cached_interests[0]

    interests = load_all_user_interests()
    _cached_interests = (interests, now)
    return interests


def clear_cache():
    """Force refresh on next call."""
    global _cached_interests
    _cached_interests = None


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

def compute_user_interest_score(
    title: Optional[str] = None,
    description: Optional[str] = None,
    interests: Optional[Set[str]] = None,
) -> float:
    """
    Score how well a video matches user interests (0-10).

    Uses simple keyword overlap:
      - 1 match = 2.0
      - 2 matches = 4.0
      - 3 matches = 6.0
      - 4+ matches = 8.0-10.0

    Args:
        title: Video title
        description: Video description (first 500 chars used)
        interests: Pre-loaded interest set (uses cached if None)

    Returns:
        float: Score in range [0, 10]
    """
    if interests is None:
        interests = get_cached_interests()

    if not interests:
        return 0.0

    text = ""
    if title:
        text += title.lower() + " "
    if description:
        text += description[:500].lower()

    if not text.strip():
        return 0.0

    # Count matches
    matched = set()
    for interest in interests:
        # Use word boundary matching for short terms, substring for longer
        if len(interest) <= 4:
            pattern = r'\b' + re.escape(interest) + r'\b'
            if re.search(pattern, text):
                matched.add(interest)
        else:
            if interest in text:
                matched.add(interest)

    match_count = len(matched)
    if match_count == 0:
        return 0.0

    # Score: each match adds 2.0, max 10
    score = min(10.0, match_count * 2.0)

    logger.debug(
        "user_interest: matched %d interests: %s -> score=%.1f",
        match_count, list(matched)[:5], score,
    )
    return round(score, 2)


# ---------------------------------------------------------------------------
# Batch scorer for DB rows
# ---------------------------------------------------------------------------

def score_video_row(row: Dict[str, Any], interests: Optional[Set[str]] = None) -> float:
    """
    Score a single DB row (dict with video fields).
    Expects keys: title, description
    """
    return compute_user_interest_score(
        title=row.get("title"),
        description=row.get("description"),
        interests=interests,
    )
