"""
User Articles API Router — Article feeds generated from video content.
"""
import logging
from datetime import date
from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from psycopg.rows import dict_row

from src.api.utils import API_PREFIX, get_db_connection, require_auth
from src.auth_service import AuthenticatedUser
from src.api.models.user_articles import (
    ArticleListItem,
    ArticleListResponse,
    ArticleDetailResponse,
    ArticleSpeaker,
    RelatedArticlesResponse,
)

router = APIRouter(prefix=f"{API_PREFIX}/user-app", tags=["user-app-articles"])
logger = logging.getLogger("user_articles.routes")

SORT_OPTIONS = {"date", "popularity", "relevance", "view_count", "subscriber_count", "channel_score"}


def _optional_auth(
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> Optional[AuthenticatedUser]:
    """Return authenticated user if token present, else None."""
    if not authorization or not authorization.startswith("Bearer "):
        return None
    try:
        return require_auth(authorization)
    except HTTPException:
        return None


@router.get(
    "/feeds/articles",
    summary="List generated articles",
    description=(
        "Browse articles generated from video transcripts. "
        "Supports filtering by category, speaker, channel, date range, keyword search, "
        "and sorting by date, popularity, relevance, view_count, subscriber_count, or channel_score."
    ),
    response_model=ArticleListResponse,
)
def list_articles(
    category: Optional[str] = Query(None, description="Category filter (comma-separated)"),
    speaker: Optional[str] = Query(None, description="Speaker name filter (partial match)"),
    channel: Optional[str] = Query(None, description="Channel name filter (partial match)"),
    speaker_id: Optional[int] = Query(None, description="Filter by speaker ID"),
    system_topic_id: Optional[int] = Query(None, description="Filter by system topic ID"),
    system_topic_slug: Optional[str] = Query(None, description="Filter by system topic slug (e.g. 'industry-analysis')"),
    category_id: Optional[int] = Query(None, description="Filter by feed category ID"),
    date_from: Optional[date] = Query(None, description="Published after this date"),
    date_to: Optional[date] = Query(None, description="Published before this date"),
    search: Optional[str] = Query(None, description="Keyword search in article title or body"),
    sort_by: str = Query("date", description="Sort order: date, popularity, relevance, view_count, subscriber_count, or channel_score"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: Optional[AuthenticatedUser] = Depends(_optional_auth),
):
    if sort_by not in SORT_OPTIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid sort_by. Must be one of: {', '.join(sorted(SORT_OPTIONS))}",
        )

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            where_clauses: list[str] = ["va.status = 'completed'"]
            extra_joins: list[str] = []
            params: list[Any] = []

            # Category filter (resolve feed_category slugs via topic_categories)
            # Categories are assigned to video topics, not to system_topics.
            # Chain: video_articles → topics (source_id=yt_video_id, source='youtube')
            #        → topic_categories → feed_categories.slug
            if category:
                slugs = [c.strip() for c in category.split(",") if c.strip()]
                if slugs:
                    # PORT FIX (youtube_lane, 2026-12-11; private defect #45): the
                    # team's filter matched categories only through topics ->
                    # topic_categories, while every card shows the categories in
                    # video_texts.categories_csv (the category classifier's output).
                    # With no `topics` rows (caption-only articles), every category
                    # returned nothing while cards said "Software". An article now
                    # matches through either path; the team's path is kept as is.
                    placeholders = ",".join(["%s"] * len(slugs))
                    where_clauses.append(
                        "("
                        " EXISTS (SELECT 1 FROM topics t_cat_slug"
                        "   JOIN topic_categories tc_slug ON tc_slug.topic_id = t_cat_slug.topic_id"
                        "   JOIN feed_categories fc_slug ON fc_slug.id = tc_slug.category_id"
                        "   WHERE t_cat_slug.source_id = va.yt_video_id AND t_cat_slug.source = 'youtube'"
                        f"    AND fc_slug.slug IN ({placeholders}))"
                        " OR EXISTS (SELECT 1 FROM feed_categories fc_csv"
                        f"   WHERE fc_csv.slug IN ({placeholders})"
                        "    AND fc_csv.name = ANY(string_to_array("
                        "      regexp_replace(COALESCE(vt.categories_csv, ''), '\\s*,\\s*', ',', 'g'), ',')))"
                        ")"
                    )
                    params.extend(slugs)
                    params.extend(slugs)

            # Speaker filter (text-based)
            if speaker:
                where_clauses.append("va.speaker_map::text ILIKE %s")
                params.append(f"%{speaker.strip()}%")

            # Channel filter
            if channel:
                where_clauses.append("c.name ILIKE %s")
                params.append(f"%{channel.strip()}%")

            # Speaker ID filter (FK-based)
            if speaker_id is not None:
                extra_joins.append(
                    "JOIN video_speaker_assignments vsa ON vsa.yt_video_id = va.yt_video_id"
                )
                where_clauses.append("vsa.speaker_id = %s")
                params.append(speaker_id)

            # System topic filter (by ID or slug)
            _resolved_system_topic_id = system_topic_id
            if _resolved_system_topic_id is None and system_topic_slug:
                cur.execute(
                    "SELECT id FROM system_topics WHERE slug = %s AND active = TRUE",
                    (system_topic_slug.strip(),),
                )
                row = cur.fetchone()
                if row:
                    _resolved_system_topic_id = row["id"]
                else:
                    # Slug doesn't match any active system topic — return empty
                    return ArticleListResponse(items=[], total=0, limit=limit, offset=offset)

            if _resolved_system_topic_id is not None:
                extra_joins.append(
                    "JOIN video_system_topic_mappings vstm ON vstm.yt_video_id = va.yt_video_id"
                )
                where_clauses.append("vstm.system_topic_id = %s")
                params.append(_resolved_system_topic_id)

            # Category ID filter (FK-based)
            if category_id is not None:
                extra_joins.append(
                    "JOIN topics t_cat ON t_cat.source_id = va.yt_video_id AND t_cat.source = 'youtube'"
                )
                extra_joins.append(
                    "JOIN topic_categories tc ON tc.topic_id = t_cat.topic_id"
                )
                where_clauses.append("tc.category_id = %s")
                params.append(category_id)

            # Date range
            if date_from:
                where_clauses.append("v.published_at >= %s")
                params.append(date_from)
            if date_to:
                where_clauses.append("v.published_at < (%s::date + INTERVAL '1 day')")
                params.append(date_to)

            # Keyword search (title OR body)
            if search:
                where_clauses.append("(va.title ILIKE %s OR va.body ILIKE %s)")
                pattern = f"%{search.strip()}%"
                params.extend([pattern, pattern])

            where_sql = " AND ".join(where_clauses)
            join_sql = "\n                    ".join(extra_joins)

            # Count total — count distinct VIDEOS, not articles. After
            # migration 174 a single video can have up to two articles
            # (source='transcription' and source='srt'); the feed dedups to
            # one card per video, so the total should match the number of
            # cards the user will see.
            cur.execute(f"""
                SELECT COUNT(DISTINCT va.yt_video_id) AS total
                FROM video_articles va
                JOIN videos v ON v.yt_video_id = va.yt_video_id
                LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                LEFT JOIN video_texts vt ON vt.yt_video_id = va.yt_video_id
                {join_sql}
                WHERE {where_sql}
            """, params)
            total = cur.fetchone()["total"]

            # ── Sorting logic ──────────────────────────────────────
            # `relevance` blends: persona importance (or views for guests),
            # engagement signals (likes/bookmarks/comments/shares), recency decay,
            # and full-text-search rank when `search` is provided.
            # `date` and `popularity` remain explicit user sorts — untouched.
            relevance_join = ""
            extra_select = ""
            sort_params: list[Any] = []
            search_rank_params: list[Any] = []

            if sort_by == "date":
                sort_expression = "v.published_at DESC NULLS LAST"
            elif sort_by == "popularity":
                sort_expression = (
                    "COALESCE(v.view_count, 0) DESC, "
                    "v.published_at DESC NULLS LAST"
                )
            elif sort_by == "view_count":
                sort_expression = (
                    "COALESCE(v.view_count, 0) DESC, "
                    "v.published_at DESC NULLS LAST"
                )
            elif sort_by == "subscriber_count":
                sort_expression = (
                    "COALESCE(c.subscribers_est, 0) DESC, "
                    "v.published_at DESC NULLS LAST"
                )
            elif sort_by == "channel_score":
                sort_expression = (
                    "COALESCE(c.score, cs.total_score, 0) DESC, "
                    "v.published_at DESC NULLS LAST"
                )
            else:  # relevance
                persona_slugs: list[str] = []
                if user:
                    cur.execute(
                        "SELECT persona_slug FROM user_personas WHERE user_id = %s::uuid",
                        (user.id,),
                    )
                    persona_slugs = [r["persona_slug"] for r in (cur.fetchall() or [])]

                # Engagement signal — weighted sum of interactions, log-scaled so
                # a viral article doesn't drown everything else out.
                # Weights: bookmark=2, comment=3, share=2, like=1 (saves/discussion > taps).
                engagement_expr = (
                    "LN(1"
                    " + (SELECT COUNT(*) FROM article_likes al3 WHERE al3.article_id = va.article_id)"
                    " + 2 * (SELECT COUNT(*) FROM article_bookmarks ab3 WHERE ab3.article_id = va.article_id)"
                    " + 3 * (SELECT COUNT(*) FROM article_comments ac3 WHERE ac3.article_id = va.article_id AND ac3.deleted_at IS NULL)"
                    " + 2 * (SELECT COUNT(*) FROM article_shares ash3 WHERE ash3.article_id = va.article_id)"
                    ")"
                )
                # Recency decay — ~21-day time constant. exp(-age_days/21): 1.0 today,
                # ~0.37 at 3 weeks, ~0.14 at 6 weeks. Stops ancient content from topping the feed
                # even if it has high persona importance.
                recency_expr = (
                    "EXP( - EXTRACT(EPOCH FROM"
                    " (NOW() - COALESCE(v.published_at, va.created_at))"
                    " ) / 86400.0 / 21.0 )"
                )
                # Channel trust modifier — multiplies the composite score so low-trust
                # channels can't win even with strong engagement (prevents the new
                # engagement blend from amplifying spam). Tag mapping mirrors the
                # ranking in migration 109, compressed to a modifier range
                # (untrusted≈0.40 → trusted≈1.25). Plus a bonus from
                # channel_scores.total_score (max 100), capped at +25%, so within a
                # tag tier the better-scoring channels get a small lift. Cap keeps
                # one high-scoring channel from monopolizing.
                trust_factor_expr = (
                    "("
                    " CASE COALESCE(c.trust_tag, 'unknown')"
                    "   WHEN 'trusted'   THEN 1.25"
                    "   WHEN 'reliable'  THEN 1.10"
                    "   WHEN 'mixed'     THEN 1.00"
                    "   WHEN 'dubious'   THEN 0.70"
                    "   WHEN 'untrusted' THEN 0.40"
                    "   ELSE 0.95"
                    " END"
                    " * (1 + LEAST(0.25, GREATEST(0, COALESCE(cs.total_score, 0) / 400.0)))"
                    ")"
                )
                trust_join = ""  # channel_scores already in base query
                # FTS rank bonus — only applied when `search` provided. Keeps the
                # ILIKE filter above (backwards compat) but adds principled ranking.
                search_rank_term = ""
                if search:
                    search_rank_term = (
                        " + 0.6 * COALESCE(ts_rank_cd(to_tsvector('english',"
                        " COALESCE(va.title,'') || ' ' || COALESCE(va.summary,'')"
                        " || ' ' || COALESCE(va.body,'')),"
                        " plainto_tsquery('english', %s)), 0)"
                    )
                    search_rank_params = [search.strip()]

                if persona_slugs:
                    # Logged-in user with personas → (persona + engagement) × recency + FTS, × trust.
                    extra_select = ", COALESCE(rel.relevance_score, 0) AS relevance_score"
                    relevance_join = """
                        LEFT JOIN (
                            SELECT t.source_id AS yt_video_id,
                                   AVG(vtpi.importance) AS relevance_score
                            FROM topics t
                            JOIN video_topic_persona_insights vtpi
                                ON vtpi.topic_id = t.topic_id
                            WHERE t.source = 'youtube'
                              AND vtpi.persona_slug = ANY(%s)
                              AND vtpi.verdict = 'important'
                            GROUP BY t.source_id
                        ) rel ON rel.yt_video_id = va.yt_video_id
                    """ + trust_join
                    sort_params = [persona_slugs]
                    sort_expression = (
                        f"( ( 1.0 * COALESCE(rel.relevance_score, 0)"
                        f" + 0.35 * {engagement_expr} ) * {recency_expr}"
                        f"{search_rank_term} )"
                        f" * {trust_factor_expr}"
                        f" DESC NULLS LAST, v.published_at DESC NULLS LAST"
                    )
                else:
                    # Guest / no personas → engagement-weighted trending with decay + FTS, × trust.
                    # log(views) instead of raw views so a 10M-view video doesn't dwarf
                    # everything; engagement gets higher weight since it's the strongest
                    # signal we have in the absence of a persona.
                    relevance_join = trust_join
                    sort_expression = (
                        f"( ( 0.4 * LN(1 + COALESCE(v.view_count, 0))"
                        f" + 0.6 * {engagement_expr} ) * {recency_expr}"
                        f"{search_rank_term} )"
                        f" * {trust_factor_expr}"
                        f" DESC NULLS LAST, v.published_at DESC NULLS LAST"
                    )

            # ── Fetch page (CTE deduplicates, outer query sorts + paginates) ──
            user_id_param = user.id if user else None
            fetch_params = (
                params
                + [user_id_param, user_id_param, user_id_param, user_id_param]
                + sort_params
                + search_rank_params
                + [limit, offset]
            )
            # ``DISTINCT ON (va.yt_video_id)`` collapses to ONE row per video,
            # picking the highest-priority article source. Migration 174
            # introduced the ``source`` column with values 'transcription' or
            # 'srt'; the diarization-derived row always wins, with the
            # SRT-derived stop-gap surfaced only when no transcription row
            # exists yet. Within the same source, newest article wins.
            cur.execute(f"""
                WITH filtered AS (
                    SELECT DISTINCT ON (va.yt_video_id) va.article_id
                    FROM video_articles va
                    JOIN videos v ON v.yt_video_id = va.yt_video_id
                    LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                    LEFT JOIN video_texts vt ON vt.yt_video_id = va.yt_video_id
                    {join_sql}
                    WHERE {where_sql}
                    ORDER BY va.yt_video_id,
                             CASE va.source
                                  WHEN 'transcription' THEN 0
                                  WHEN 'srt'           THEN 1
                                  ELSE 2
                             END,
                             va.created_at DESC
                )
                SELECT
                    va.article_id,
                    va.yt_video_id,
                    va.title,
                    va.summary,
                    va.tags,
                    va.speaker_map,
                    va.source,
                    va.created_at,
                    c.name AS channel_name,
                    v.published_at,
                    v.thumbnail_url,
                    vt.categories_csv,
                    COALESCE(v.view_count, 0) AS view_count,
                    (SELECT COUNT(*) FROM article_likes al WHERE al.article_id = va.article_id) AS like_count,
                    (SELECT COUNT(*) FROM article_comments ac WHERE ac.article_id = va.article_id AND ac.deleted_at IS NULL) AS comment_count,
                    CASE WHEN %s::text IS NULL THEN FALSE
                         ELSE EXISTS(SELECT 1 FROM article_likes al2 WHERE al2.article_id = va.article_id AND al2.user_id = %s)
                    END AS is_liked,
                    CASE WHEN %s::text IS NULL THEN FALSE
                         ELSE EXISTS(SELECT 1 FROM article_bookmarks ab WHERE ab.article_id = va.article_id AND ab.user_id = %s)
                    END AS is_bookmarked,
                    COALESCE(c.score, cs.total_score) AS channel_score,
                    c.subscribers_est AS subscriber_count,
                    c.trust_tag
                    {extra_select}
                FROM filtered f
                JOIN video_articles va ON va.article_id = f.article_id
                JOIN videos v ON v.yt_video_id = va.yt_video_id
                LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                LEFT JOIN video_texts vt ON vt.yt_video_id = va.yt_video_id
                LEFT JOIN channel_scores cs ON cs.yt_channel_id = v.yt_channel_id
                {relevance_join}
                ORDER BY {sort_expression}
                LIMIT %s OFFSET %s
            """, fetch_params)
            rows = cur.fetchall() or []

        items = []
        for r in rows:
            # Parse categories from CSV
            cats_csv = r.get("categories_csv") or ""
            categories = [c.strip() for c in cats_csv.split(",") if c.strip()] if cats_csv else []

            # Extract speaker names from speaker_map JSON
            smap = r.get("speaker_map") or {}
            if isinstance(smap, str):
                try:
                    smap = __import__("json").loads(smap)
                except Exception:
                    smap = {}
            speaker_names = list(set(smap.values())) if isinstance(smap, dict) else []

            # Parse tags from JSONB
            tags_raw = r.get("tags") or []
            if isinstance(tags_raw, str):
                try:
                    tags_raw = __import__("json").loads(tags_raw)
                except Exception:
                    tags_raw = []

            items.append(ArticleListItem(
                article_id=r["article_id"],
                yt_video_id=r["yt_video_id"],
                title=r["title"],
                summary=r.get("summary") or "",
                thumbnail_url=r.get("thumbnail_url"),
                channel_name=r.get("channel_name"),
                tags=tags_raw if isinstance(tags_raw, list) else [],
                categories=categories,
                speaker_names=speaker_names,
                like_count=r.get("like_count", 0),
                comment_count=r.get("comment_count", 0),
                view_count=r.get("view_count", 0),
                is_liked=bool(r.get("is_liked", False)),
                is_bookmarked=bool(r.get("is_bookmarked", False)),
                published_at=r.get("published_at"),
                created_at=r.get("created_at"),
                channel_score=float(r["channel_score"]) if r.get("channel_score") is not None else None,
                subscriber_count=r.get("subscriber_count"),
                trust_tag=r.get("trust_tag"),
                source=r["source"],
            ))

    finally:
        conn.close()

    return ArticleListResponse(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/feeds/articles/{article_id}",
    summary="Single article detail",
    description="Returns the full generated article by its article_id.",
    response_model=ArticleDetailResponse,
)
def get_article_detail(
    article_id: int,
    user: AuthenticatedUser = Depends(require_auth),
):
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            # Fetch article
            cur.execute("""
                SELECT
                    va.article_id,
                    va.yt_video_id,
                    va.title,
                    va.summary,
                    va.body,
                    va.key_takeaways,
                    va.tags,
                    va.speakers,
                    va.speaker_map,
                    va.source,
                    va.created_at,
                    va.updated_at,
                    c.name AS channel_name,
                    v.published_at,
                    v.thumbnail_url,
                    vt.categories_csv,
                    COALESCE(v.view_count, 0) AS view_count,
                    (SELECT COUNT(*) FROM article_likes WHERE article_id = va.article_id) AS like_count,
                    (SELECT COUNT(*) FROM article_comments WHERE article_id = va.article_id AND deleted_at IS NULL) AS comment_count,
                    (SELECT COUNT(*) FROM article_shares WHERE article_id = va.article_id) AS share_count,
                    (SELECT COUNT(*) FROM article_bookmarks WHERE article_id = va.article_id) AS bookmark_count,
                    EXISTS(SELECT 1 FROM article_likes WHERE article_id = va.article_id AND user_id = %s) AS is_liked,
                    EXISTS(SELECT 1 FROM article_bookmarks WHERE article_id = va.article_id AND user_id = %s) AS is_bookmarked
                FROM video_articles va
                JOIN videos v ON v.yt_video_id = va.yt_video_id
                LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                LEFT JOIN video_texts vt ON vt.yt_video_id = va.yt_video_id
                WHERE va.article_id = %s AND va.status = 'completed'
            """, (user.id, user.id, article_id))
            row = cur.fetchone()

            if not row:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Article {article_id} not found",
                )

            # Fetch topic titles
            cur.execute("""
                SELECT title FROM topics
                WHERE source_id = %s AND source = 'youtube'
                ORDER BY topic_id
            """, (row["yt_video_id"],))
            topic_rows = cur.fetchall() or []
            topic_titles = [t["title"] for t in topic_rows]

    finally:
        conn.close()

    import json as _json

    # Parse categories
    cats_csv = row.get("categories_csv") or ""
    categories = [c.strip() for c in cats_csv.split(",") if c.strip()] if cats_csv else []

    # Parse JSONB fields (psycopg3 dict_row returns dicts, but be safe)
    def _parse_jsonb(val, default):
        if val is None:
            return default
        if isinstance(val, (list, dict)):
            return val
        if isinstance(val, str):
            try:
                return _json.loads(val)
            except Exception:
                return default
        return default

    smap = _parse_jsonb(row.get("speaker_map"), {})
    key_takeaways = _parse_jsonb(row.get("key_takeaways"), [])
    tags = _parse_jsonb(row.get("tags"), [])
    speakers_raw = _parse_jsonb(row.get("speakers"), [])
    speakers = [ArticleSpeaker(**s) if isinstance(s, dict) else s for s in speakers_raw]

    # Channel hint
    channel_name = row.get("channel_name") or ""
    channel_hint = f"Shared on {channel_name}" if channel_name else ""

    # Thumbnail — from DB or fallback to YouTube default
    thumbnail_url = row.get("thumbnail_url") or ""
    if not thumbnail_url:
        thumbnail_url = f"https://img.youtube.com/vi/{row['yt_video_id']}/maxresdefault.jpg"

    # Estimated read time (average 200 words per minute)
    body = row.get("body") or ""
    word_count = len(body.split())
    estimated_read_time = max(1, round(word_count / 200))

    return ArticleDetailResponse(
        article_id=row["article_id"],
        yt_video_id=row["yt_video_id"],
        title=row["title"],
        summary=row.get("summary") or "",
        body=body,
        thumbnail_url=thumbnail_url,
        channel_name=channel_name,
        channel_hint=channel_hint,
        key_takeaways=key_takeaways,
        tags=tags,
        speakers=speakers,
        speaker_map=smap,
        categories=categories,
        topics=topic_titles,
        like_count=row.get("like_count", 0),
        comment_count=row.get("comment_count", 0),
        share_count=row.get("share_count", 0),
        bookmark_count=row.get("bookmark_count", 0),
        view_count=row.get("view_count", 0),
        is_liked=bool(row.get("is_liked", False)),
        is_bookmarked=bool(row.get("is_bookmarked", False)),
        published_at=row.get("published_at"),
        estimated_read_time_minutes=estimated_read_time,
        created_at=row.get("created_at"),
        updated_at=row.get("updated_at"),
        source=row["source"],
    )


def _row_to_article_list_item(r: dict) -> ArticleListItem:
    """Hydrate an ArticleListItem from a row produced by _RELATED_SELECT_SQL."""
    import json as _json

    cats_csv = r.get("categories_csv") or ""
    categories = [c.strip() for c in cats_csv.split(",") if c.strip()] if cats_csv else []

    smap = r.get("speaker_map") or {}
    if isinstance(smap, str):
        try:
            smap = _json.loads(smap)
        except Exception:
            smap = {}
    speaker_names = list(set(smap.values())) if isinstance(smap, dict) else []

    tags_raw = r.get("tags") or []
    if isinstance(tags_raw, str):
        try:
            tags_raw = _json.loads(tags_raw)
        except Exception:
            tags_raw = []

    return ArticleListItem(
        article_id=r["article_id"],
        yt_video_id=r["yt_video_id"],
        title=r["title"],
        summary=r.get("summary") or "",
        thumbnail_url=r.get("thumbnail_url"),
        channel_name=r.get("channel_name"),
        tags=tags_raw if isinstance(tags_raw, list) else [],
        categories=categories,
        speaker_names=speaker_names,
        like_count=r.get("like_count", 0),
        comment_count=r.get("comment_count", 0),
        view_count=r.get("view_count", 0),
        is_liked=bool(r.get("is_liked", False)),
        is_bookmarked=bool(r.get("is_bookmarked", False)),
        published_at=r.get("published_at"),
        created_at=r.get("created_at"),
        channel_score=float(r["channel_score"]) if r.get("channel_score") is not None else None,
        subscriber_count=r.get("subscriber_count"),
        trust_tag=r.get("trust_tag"),
        source=r["source"],
    )


# Shared SELECT clause for "related article" rails.
# Placeholders: %s (user_id) × 4 for is_liked / is_bookmarked CASE expressions.
# SQL fragment that hides the SRT-derived stop-gap row (source='srt') for any
# video that already has a transcription-derived row. Apply alongside
# ``WHERE va.status = 'completed'`` in any list-style query against
# video_articles to keep at most one card per video. The single-article-by-PK
# detail endpoint does NOT need this — it's keyed by article_id.
_PREFER_TRANSCRIPTION_SQL = """
    AND (
        va.source = 'transcription'
        OR NOT EXISTS (
            SELECT 1 FROM video_articles va_t
             WHERE va_t.yt_video_id = va.yt_video_id
               AND va_t.source = 'transcription'
               AND va_t.status = 'completed'
        )
    )
"""

_RELATED_SELECT_SQL = """
    SELECT
        va.article_id,
        va.yt_video_id,
        va.title,
        va.summary,
        va.tags,
        va.speaker_map,
        va.source,
        va.created_at,
        c.name AS channel_name,
        v.published_at,
        v.thumbnail_url,
        vt.categories_csv,
        COALESCE(v.view_count, 0) AS view_count,
        (SELECT COUNT(*) FROM article_likes al WHERE al.article_id = va.article_id) AS like_count,
        (SELECT COUNT(*) FROM article_comments ac WHERE ac.article_id = va.article_id AND ac.deleted_at IS NULL) AS comment_count,
        CASE WHEN %s::text IS NULL THEN FALSE
             ELSE EXISTS(SELECT 1 FROM article_likes al2 WHERE al2.article_id = va.article_id AND al2.user_id = %s)
        END AS is_liked,
        CASE WHEN %s::text IS NULL THEN FALSE
             ELSE EXISTS(SELECT 1 FROM article_bookmarks ab WHERE ab.article_id = va.article_id AND ab.user_id = %s)
        END AS is_bookmarked,
        COALESCE(c.score, cs.total_score) AS channel_score,
        c.subscribers_est AS subscriber_count,
        c.trust_tag
"""


@router.get(
    "/feeds/articles/{article_id}/related",
    summary="Related articles for an article detail page",
    description=(
        "Returns three rails of related articles for an article detail page:\n"
        "- `more_from_channel`: other articles from the same channel, newest first.\n"
        "- `from_same_speakers`: articles featuring at least one of the same speakers, from a different channel.\n"
        "- `similar_topics`: articles sharing at least one system topic, from a different channel.\n\n"
        "An article may appear in multiple rails. Auth is optional — `is_liked`/`is_bookmarked` are `false` for guests."
    ),
    response_model=RelatedArticlesResponse,
)
def get_related_articles(
    article_id: int,
    limit: int = Query(6, ge=1, le=20, description="Max items per rail (default 6)"),
    user: Optional[AuthenticatedUser] = Depends(_optional_auth),
):
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            # Resolve source article → yt_video_id + channel
            cur.execute("""
                SELECT va.yt_video_id, v.yt_channel_id
                FROM video_articles va
                JOIN videos v ON v.yt_video_id = va.yt_video_id
                WHERE va.article_id = %s AND va.status = 'completed'
            """, (article_id,))
            src = cur.fetchone()
            if not src:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Article {article_id} not found",
                )
            src_video_id = src["yt_video_id"]
            src_channel_id = src["yt_channel_id"]

            user_id_param = user.id if user else None
            user_params = [user_id_param, user_id_param, user_id_param, user_id_param]

            # ── Rail 1: more_from_channel ────────────────────────────────
            channel_rows: list[dict] = []
            if src_channel_id:
                cur.execute(
                    f"""
                    {_RELATED_SELECT_SQL}
                    FROM video_articles va
                    JOIN videos v ON v.yt_video_id = va.yt_video_id
                    LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                    LEFT JOIN video_texts vt ON vt.yt_video_id = va.yt_video_id
                    LEFT JOIN channel_scores cs ON cs.yt_channel_id = v.yt_channel_id
                    WHERE va.status = 'completed'
                      AND va.article_id != %s
                      AND v.yt_channel_id = %s
                      {_PREFER_TRANSCRIPTION_SQL}
                    ORDER BY v.published_at DESC NULLS LAST
                    LIMIT %s
                    """,
                    user_params + [article_id, src_channel_id, limit],
                )
                channel_rows = cur.fetchall() or []

            # ── Rail 2: from_same_speakers (exclude same-channel) ────────
            # Find source speakers via video_speaker_assignments
            cur.execute(
                """
                SELECT DISTINCT speaker_id
                FROM video_speaker_assignments
                WHERE yt_video_id = %s
                """,
                (src_video_id,),
            )
            speaker_ids = [r["speaker_id"] for r in (cur.fetchall() or [])]

            speaker_rows: list[dict] = []
            if speaker_ids:
                cur.execute(
                    f"""
                    WITH candidates AS (
                        SELECT va.article_id,
                               COUNT(DISTINCT vsa.speaker_id) AS shared_count
                        FROM video_articles va
                        JOIN videos v ON v.yt_video_id = va.yt_video_id
                        JOIN video_speaker_assignments vsa ON vsa.yt_video_id = va.yt_video_id
                        WHERE va.status = 'completed'
                          AND va.article_id != %s
                          AND (v.yt_channel_id IS DISTINCT FROM %s)
                          AND vsa.speaker_id = ANY(%s)
                          {_PREFER_TRANSCRIPTION_SQL}
                        GROUP BY va.article_id
                    )
                    {_RELATED_SELECT_SQL}
                           , cand.shared_count
                    FROM candidates cand
                    JOIN video_articles va ON va.article_id = cand.article_id
                    JOIN videos v ON v.yt_video_id = va.yt_video_id
                    LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                    LEFT JOIN video_texts vt ON vt.yt_video_id = va.yt_video_id
                    LEFT JOIN channel_scores cs ON cs.yt_channel_id = v.yt_channel_id
                    ORDER BY cand.shared_count DESC, v.published_at DESC NULLS LAST
                    LIMIT %s
                    """,
                    [article_id, src_channel_id, speaker_ids] + user_params + [limit],
                )
                speaker_rows = cur.fetchall() or []

            # ── Rail 3: similar_topics (exclude same-channel) ────────────
            cur.execute(
                """
                SELECT DISTINCT system_topic_id
                FROM video_system_topic_mappings
                WHERE yt_video_id = %s
                """,
                (src_video_id,),
            )
            topic_ids = [r["system_topic_id"] for r in (cur.fetchall() or [])]

            topic_rows: list[dict] = []
            if topic_ids:
                cur.execute(
                    f"""
                    WITH candidates AS (
                        SELECT va.article_id,
                               COUNT(DISTINCT vstm.system_topic_id) AS shared_count
                        FROM video_articles va
                        JOIN videos v ON v.yt_video_id = va.yt_video_id
                        JOIN video_system_topic_mappings vstm ON vstm.yt_video_id = va.yt_video_id
                        WHERE va.status = 'completed'
                          AND va.article_id != %s
                          AND (v.yt_channel_id IS DISTINCT FROM %s)
                          AND vstm.system_topic_id = ANY(%s)
                          {_PREFER_TRANSCRIPTION_SQL}
                        GROUP BY va.article_id
                    )
                    {_RELATED_SELECT_SQL}
                           , cand.shared_count
                    FROM candidates cand
                    JOIN video_articles va ON va.article_id = cand.article_id
                    JOIN videos v ON v.yt_video_id = va.yt_video_id
                    LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                    LEFT JOIN video_texts vt ON vt.yt_video_id = va.yt_video_id
                    LEFT JOIN channel_scores cs ON cs.yt_channel_id = v.yt_channel_id
                    ORDER BY cand.shared_count DESC, v.published_at DESC NULLS LAST
                    LIMIT %s
                    """,
                    [article_id, src_channel_id, topic_ids] + user_params + [limit],
                )
                topic_rows = cur.fetchall() or []

    finally:
        conn.close()

    return RelatedArticlesResponse(
        more_from_channel=[_row_to_article_list_item(r) for r in channel_rows],
        from_same_speakers=[_row_to_article_list_item(r) for r in speaker_rows],
        similar_topics=[_row_to_article_list_item(r) for r in topic_rows],
    )
