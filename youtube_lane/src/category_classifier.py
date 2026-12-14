"""
Category classifier helpers for feed_categories / topic_categories.

Provides:
  - fetch_active_categories()  → list of {id, name, slug}
  - build_category_prompt_fragment() → string to inject into LLM prompts
  - build_category_prompt_fragment_batch() → for multi-topic LLM calls
  - parse_categories_from_llm(raw, categories) → list of category_ids
  - persist_topic_categories(cur, topic_id, category_ids, confidence)
"""
import os
import logging
import re
import time
from typing import Any, Dict, List, Optional

from psycopg.rows import dict_row  # type: ignore

logger = logging.getLogger("category_classifier")

_PROMPTS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "prompts"))

# ---------------------------------------------------------------------------
# DB helper (reuse pattern from ai_pis modules)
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
# Fetch categories
# ---------------------------------------------------------------------------

_CATEGORIES_CACHE: Optional[List[Dict[str, Any]]] = None
_CATEGORIES_CACHE_TS: float = 0.0
_CACHE_TTL = 300  # 5 minutes


def fetch_active_categories(conn=None) -> List[Dict[str, Any]]:
    """Return active feed categories. Caches for 5 min."""
    global _CATEGORIES_CACHE, _CATEGORIES_CACHE_TS

    now = time.time()
    if _CATEGORIES_CACHE is not None and (now - _CATEGORIES_CACHE_TS) < _CACHE_TTL:
        return _CATEGORIES_CACHE

    close_conn = False
    if conn is None:
        conn = _get_conn()
        close_conn = True
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT id, name, slug FROM feed_categories WHERE active = TRUE AND confirmed = TRUE ORDER BY sort_order"
            )
            rows = cur.fetchall() or []
            result = [{"id": r["id"], "name": r["name"], "slug": r["slug"]} for r in rows]
            _CATEGORIES_CACHE = result
            _CATEGORIES_CACHE_TS = now
            return result
    finally:
        if close_conn:
            _put_conn(conn)


def invalidate_cache():
    """Clear the in-memory category cache."""
    global _CATEGORIES_CACHE, _CATEGORIES_CACHE_TS
    _CATEGORIES_CACHE = None
    _CATEGORIES_CACHE_TS = 0.0


# ---------------------------------------------------------------------------
# Prompt helpers — load from prompt files
# ---------------------------------------------------------------------------

def build_category_prompt_fragment(categories: Optional[List[Dict[str, Any]]] = None) -> str:
    """
    Build a prompt fragment for single-topic LLM calls (e.g., ClusteringAgent).
    Loads template from prompts/category_classification_fragment.txt
    """
    if categories is None:
        categories = fetch_active_categories()
    if not categories:
        return ""

    names_str = ", ".join(c["name"] for c in categories)
    try:
        template = _load_prompt_file("category_classification_fragment.txt")
        return template.format(category_names=names_str)
    except FileNotFoundError:
        logger.warning("category_classification_fragment.txt not found, skipping category prompt")
        return ""


def build_category_prompt_fragment_batch(categories: Optional[List[Dict[str, Any]]] = None) -> str:
    """
    Build a prompt fragment for batch/multi-topic LLM calls (e.g., SRT topic gen).
    Loads template from prompts/category_classification_batch_fragment.txt
    """
    if categories is None:
        categories = fetch_active_categories()
    if not categories:
        return ""

    names_str = ", ".join(c["name"] for c in categories)
    try:
        template = _load_prompt_file("category_classification_batch_fragment.txt")
        return template.format(category_names=names_str)
    except FileNotFoundError:
        logger.warning("category_classification_batch_fragment.txt not found, skipping category prompt")
        return ""


# ---------------------------------------------------------------------------
# Parse & persist
# ---------------------------------------------------------------------------

def _slugify(name: str) -> str:
    """Convert category name to slug: lowercase, strip, replace spaces with hyphens."""
    slug = re.sub(r"[^a-z0-9\s-]", "", name.lower().strip())
    slug = re.sub(r"[\s]+", "-", slug)
    return slug.strip("-")


_MAX_CATEGORIES = 20  # Hard cap on total active categories


def _create_category(conn, name: str) -> Optional[Dict[str, Any]]:
    """
    Insert a new category into feed_categories and return it.
    Guards: name validation, word count (1-3), hard cap on total categories.
    Deduplication is handled by LLM prompt — not code-level fuzzy matching.
    """
    name = name.strip()
    if not name or name.lower() in ("general", "other", "miscellaneous") or len(name) > 30:
        return None

    # Keep style consistent: 1-3 words only
    if len(name.split()) > 3:
        return None

    slug = _slugify(name)
    if not slug:
        return None

    # Hard cap check — use fresh COUNT instead of cached list so the cap
    # actually fires within a single run (previous behaviour used a 5-min
    # cached list, so the check always saw the stale count and new rows
    # kept getting created past the cap).
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT COUNT(*) AS c FROM feed_categories WHERE active = TRUE")
            row = cur.fetchone()
            active_count = int(row["c"] if isinstance(row, dict) else row[0]) if row else 0
    except Exception as exc:
        logger.warning("Failed to count active categories, falling back to cached list: %s", exc)
        active_count = len(fetch_active_categories(conn))

    if active_count >= _MAX_CATEGORIES:
        logger.info("Category cap reached (%d active), skipping auto-create of '%s'", active_count, name)
        return None

    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                INSERT INTO feed_categories (name, slug, sort_order, active, confirmed)
                VALUES (%s, %s, (SELECT COALESCE(MAX(sort_order), 0) + 1 FROM feed_categories), TRUE, FALSE)
                ON CONFLICT (slug) DO NOTHING
                RETURNING id, name, slug
                """,
                (name, slug),
            )
            row = cur.fetchone()
            if row:
                conn.commit()
                invalidate_cache()
                logger.info("Auto-created category: %s (id=%s)", name, row["id"])
                return {"id": row["id"], "name": row["name"], "slug": row["slug"]}
            else:
                # slug already existed — fetch it
                cur.execute(
                    "SELECT id, name, slug FROM feed_categories WHERE slug = %s AND active = TRUE",
                    (slug,),
                )
                existing_row = cur.fetchone()
                return {"id": existing_row["id"], "name": existing_row["name"], "slug": existing_row["slug"]} if existing_row else None
    except Exception as exc:
        logger.warning("Failed to auto-create category '%s': %s", name, exc)
        return None


def parse_categories_from_llm(
    raw_categories: Any,
    known_categories: Optional[List[Dict[str, Any]]] = None,
    conn=None,
    auto_create: bool = True,
    require_at_least_one: bool = True,
) -> List[int]:
    """
    Parse LLM-returned category names and map to category IDs.
    If auto_create=True and conn is provided, unknown categories are created automatically.

    When require_at_least_one=True (default) and no category could be matched from the
    LLM output, falls back to the first active category (by sort_order) so every topic
    ends up with at least one category. Returns [] only if the feed_categories table
    itself is empty.

    Returns list of matched category_id values.
    """
    if known_categories is None:
        known_categories = fetch_active_categories()

    def _fallback() -> List[int]:
        """Pick the first active category as a safety-net when LLM output is unusable."""
        if require_at_least_one and known_categories:
            fallback_id = known_categories[0]["id"]
            fallback_name = known_categories[0]["name"]
            logger.warning(
                "Category fallback engaged — no usable category from LLM, assigning '%s' (id=%s)",
                fallback_name, fallback_id,
            )
            return [fallback_id]
        return []

    if not raw_categories or not isinstance(raw_categories, list):
        return _fallback()

    name_to_id = {c["name"].lower(): c["id"] for c in known_categories}

    matched: List[int] = []
    for cat_name in raw_categories:
        if not isinstance(cat_name, str):
            continue
        cat_lower = cat_name.strip().lower()

        # Skip "General"
        if cat_lower == "general":
            continue

        if cat_lower in name_to_id:
            matched.append(name_to_id[cat_lower])
        else:
            # Fuzzy: check if any known category name is contained
            fuzzy_match = None
            for known_name, cid in name_to_id.items():
                if known_name in cat_lower or cat_lower in known_name:
                    fuzzy_match = cid
                    break

            if fuzzy_match:
                matched.append(fuzzy_match)
            elif auto_create and conn is not None:
                new_cat = _create_category(conn, cat_name.strip())
                if new_cat:
                    matched.append(new_cat["id"])
                    # Update local lookup for subsequent items in same batch
                    name_to_id[new_cat["name"].lower()] = new_cat["id"]

    deduped = list(set(matched))
    if not deduped:
        return _fallback()
    return deduped


def persist_topic_categories(
    cur,
    topic_id: int,
    category_ids: List[int],
    confidence: float = 1.0,
) -> None:
    """Insert topic→category mappings. Skips duplicates."""
    for cid in category_ids:
        try:
            cur.execute(
                """
                INSERT INTO topic_categories (topic_id, category_id, confidence)
                VALUES (%s, %s, %s)
                ON CONFLICT (topic_id, category_id) DO UPDATE SET confidence = EXCLUDED.confidence
                """,
                (topic_id, cid, confidence),
            )
        except Exception as exc:
            logger.warning("Failed to persist topic_category (%s, %s): %s", topic_id, cid, exc)


# ---------------------------------------------------------------------------
# Video-level classification (no `topics` row required)
#
# The diarization pipeline assigns categories per-topic via persist_topic_categories
# above. The SRT-article path (src/jobs/srt_backfill_cron.py) does not generate
# `topics` rows, so it cannot use that chain. Instead it calls
# classify_video_to_categories(...) below — one LLM call per video that maps
# the video text to existing feed_categories names, persists the joined names
# to video_texts.categories_csv (display surface), and returns the matched
# category_ids for any caller that wants to do further wiring.
# ---------------------------------------------------------------------------

def _call_openrouter(prompt: str) -> str:
    """Single OpenRouter chat-completion call, identical pattern to
    src/system_topic_classifier.py:_call_llm. Inlined here so the module has
    no cross-classifier dependency."""
    import httpx
    try:
        from src.settings_provider import get_secret, get_setting_value as _gsv
    except Exception:
        get_secret = lambda k, d=None: os.getenv(k, d)  # type: ignore
        _gsv = lambda k, d=None: os.getenv(k, d)  # type: ignore

    api_key = get_secret("OPENROUTER_API_KEY") or os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY not configured")
    model = _gsv("OPENROUTER_MODEL") or os.getenv("OPENROUTER_MODEL", "google/gemini-2.5-flash")

    t0 = time.time()
    resp = httpx.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
        },
        timeout=60.0,
    )
    elapsed_ms = int((time.time() - t0) * 1000)
    try:
        from src.llm_usage_tracker import track_llm_usage, extract_usage
        if resp.status_code != 200:
            track_llm_usage(module="category_classifier", step_label="classify_video_categories",
                            model=model, http_status=resp.status_code, latency_ms=elapsed_ms,
                            error=f"HTTP {resp.status_code}")
        else:
            track_llm_usage(module="category_classifier", step_label="classify_video_categories",
                            model=model, http_status=resp.status_code, latency_ms=elapsed_ms,
                            **extract_usage(resp.json()))
    except Exception:
        pass
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def _persist_categories_csv(conn, yt_video_id: str, names: List[str]) -> None:
    """Write a comma-joined list of category names to video_texts.categories_csv.
    Does not touch any other column. Upserts the row when it doesn't exist."""
    csv = ",".join(n for n in names if n).strip(",")
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO video_texts (yt_video_id, categories_csv, created_at, updated_at)
            VALUES (%s, %s, NOW(), NOW())
            ON CONFLICT (yt_video_id) DO UPDATE SET
                categories_csv = EXCLUDED.categories_csv,
                updated_at = NOW()
            """,
            (yt_video_id, csv if csv else None),
        )
    conn.commit()


def classify_video_to_categories(
    yt_video_id: str,
    *,
    title: str,
    summary: str,
    conn=None,
    auto_create: bool = False,
) -> List[int]:
    """Map a single video to existing feed_categories (no topics required).

    Used by the SRT-article path where ``topics`` rows don't exist. Performs
    one LLM call, parses the response against the active feed_categories
    list, and writes the joined category names to ``video_texts.categories_csv``
    (the display field consumed by user_articles feed cards).

    ``auto_create`` defaults to False because new categories should only be
    introduced through the diarization-pipeline path that gets human review.

    Returns the list of matched ``feed_categories.id`` values. Returns ``[]``
    when no categories can be matched (rare — ``parse_categories_from_llm``
    falls back to the first active category by default).
    """
    close_conn = False
    if conn is None:
        conn = _get_conn()
        close_conn = True

    try:
        active = fetch_active_categories(conn)
        if not active:
            logger.info("classify_video_to_categories: no active categories; skip")
            return []

        names_str = ", ".join(c["name"] for c in active)
        text = (summary or "")[:6000]
        prompt = (
            "You are categorising a video into one or more existing feed categories.\n\n"
            f"Existing categories: [{names_str}]\n\n"
            "Rules:\n"
            "- Pick 1-3 categories from the existing list above that best fit the video.\n"
            "- Always return at least ONE existing category — pick the closest match if the fit is only loose.\n"
            "- Do NOT invent new category names. Do NOT return 'General', 'Other', or 'Miscellaneous'.\n"
            "- Output strictly a JSON array of category names, e.g. [\"AI Research\", \"Finance\"]\n"
            "- Do not wrap the array in any other object.\n\n"
            f"Video title: {title}\n\nVideo content:\n{text}\n"
        )

        try:
            raw = _call_openrouter(prompt)
        except Exception as exc:
            logger.warning("classify_video_to_categories: LLM call failed for %s: %s", yt_video_id, exc)
            return []

        # The LLM may return "[...]" possibly fenced; normalise.
        import json as _json
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned)
        try:
            parsed = _json.loads(cleaned)
        except Exception:
            logger.warning("classify_video_to_categories: failed to parse LLM JSON for %s: %.200s", yt_video_id, raw)
            return []

        if not isinstance(parsed, list):
            logger.warning("classify_video_to_categories: LLM did not return an array for %s", yt_video_id)
            return []

        matched_ids = parse_categories_from_llm(
            parsed,
            known_categories=active,
            conn=conn,
            auto_create=auto_create,
            require_at_least_one=True,
        )

        # Translate matched IDs back to display names (preserves prompt order
        # through the active list). De-dupes naturally because matched_ids is
        # already a set internally.
        id_to_name = {c["id"]: c["name"] for c in active}
        names = [id_to_name[i] for i in matched_ids if i in id_to_name]

        if names:
            try:
                _persist_categories_csv(conn, yt_video_id, names)
            except Exception:
                logger.exception("classify_video_to_categories: persist failed for %s", yt_video_id)

        logger.info("classify_video_to_categories: %s -> %s", yt_video_id, names)
        return matched_ids
    finally:
        if close_conn:
            _put_conn(conn)
