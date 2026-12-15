from typing import Optional, Any, Dict, List
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from psycopg.rows import dict_row
from src.auth_service import AuthenticatedUser

from src.api.utils import (
    get_db_connection, require_auth, API_PREFIX,
    parse_iso_date, parse_iso_datetime, normalize_query_value,
)

router = APIRouter(prefix=f"{API_PREFIX}", tags=["jobs"])


@router.get("/runs")
def list_runs(
    source: Optional[str] = Query(None, description="SUBSCRIPTIONS | HOME | NEW_TO_YOU | AI_FILTERED | KEYWORDS | CHIP_ROTATION"),
    status: Optional[str] = Query(None, description="SUCCESS | PARTIAL | FAILED | IN_PROGRESS"),
    chip_label: Optional[str] = Query(None, alias="chipLabel", description="Filter chip-rotation runs by chip label (e.g. 'AI', 'New to you')"),
    period: Optional[str] = Query(None, description="today|24h|7d|30d"),
    from_: Optional[str] = Query(None, alias="from", description="ISO datetime inclusive lower bound for startedAt"),
    to: Optional[str] = Query(None, alias="to", description="ISO datetime inclusive upper bound for startedAt"),
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0),
    index: Optional[int] = Query(None, ge=0, description="0-based page index (overrides offset if provided)"),
    # extra pagination params tolerated for compatibility, ignored internally
    page: Optional[int] = Query(None),
    perPage: Optional[int] = Query(None),
    pageIndex: Optional[int] = Query(None),
    pageSize: Optional[int] = Query(None),
    auth: None = Depends(require_auth),
):
    """
    List ingestion_runs with filters and pagination.
    Compatible with legacy clients that pass page/perPage/pageIndex/pageSize.
    """
    # Normalize and validate filters
    source_filter = normalize_query_value(source)
    if source_filter:
        source_filter = source_filter.upper()
        if source_filter not in {"SUBSCRIPTIONS", "HOME", "NEW_TO_YOU", "AI_FILTERED", "KEYWORDS", "CHIP_ROTATION"}:
            raise HTTPException(status_code=400, detail={"error": "Invalid 'source' parameter; expected SUBSCRIPTIONS|HOME|NEW_TO_YOU|AI_FILTERED|KEYWORDS|CHIP_ROTATION"})

    chip_label_filter = normalize_query_value(chip_label)
    if chip_label_filter:
        chip_label_filter = chip_label_filter.strip()

    status_filter = normalize_query_value(status)
    if status_filter:
        status_filter = status_filter.upper()
        if status_filter not in {"SUCCESS", "PARTIAL", "FAILED", "IN_PROGRESS"}:
            raise HTTPException(status_code=400, detail={"error": "Invalid 'status' parameter; expected SUCCESS|PARTIAL|FAILED|IN_PROGRESS"})

    period_filter = normalize_query_value(period)

    # Parse explicit from/to
    from_dt: Optional[datetime] = None
    to_dt: Optional[datetime] = None
    if from_:
        from_dt = parse_iso_datetime(from_)
        if from_dt is None:
            raise HTTPException(status_code=400, detail={"error": "Invalid 'from' datetime format"})
    if to:
        to_parsed = parse_iso_datetime(to)
        if to_parsed is None:
            raise HTTPException(status_code=400, detail={"error": "Invalid 'to' datetime format"})
        # When date-only provided (YYYY-MM-DD), expand to end-of-day UTC
        if len(to) == 10:
            to_dt = datetime.combine(to_parsed.date(), datetime.max.time(), tzinfo=timezone.utc)
        else:
            to_dt = to_parsed

    # Derive period window if provided (used only when explicit from/to not provided)
    def _parse_range_token(value: Optional[str], default_token: str) -> tuple[datetime, str]:
        token = normalize_query_value(value) or default_token
        token = token.lower()
        if token not in {"24h", "7d", "30d"}:
            token = default_token
        now = datetime.now(timezone.utc)
        delta = timedelta(hours=24) if token == "24h" else (timedelta(days=7) if token == "7d" else timedelta(days=30))
        return now - delta, token

    period_from_dt: Optional[datetime] = None
    period_to_dt: Optional[datetime] = None
    if period_filter and (from_dt is None and to_dt is None):
        token = period_filter.lower()
        if token == "today":
            now = datetime.now(timezone.utc)
            period_from_dt = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
            period_to_dt = now
        elif token in {"24h", "7d", "30d"}:
            since_ts, _ = _parse_range_token(token, "7d")
            period_from_dt = since_ts
            period_to_dt = None
        else:
            raise HTTPException(status_code=400, detail={"error": "Invalid 'period' token; use today|24h|7d|30d"})

    # Effective bounds
    lower_dt = from_dt or period_from_dt
    upper_dt = to_dt or period_to_dt

    effective_offset = offset if index is None else index * limit

    conn = get_db_connection()
    try:
        # Build WHERE dynamically so Postgres can use indexes
        conditions: List[str] = []
        params: List[Any] = []
        if source_filter:
            conditions.append("source::text = %s")
            params.append(source_filter)
        if chip_label_filter:
            conditions.append("chip_label = %s")
            params.append(chip_label_filter)
        if status_filter:
            conditions.append("status::text = %s")
            params.append(status_filter)
        if lower_dt:
            conditions.append("started_at >= %s::timestamptz")
            params.append(lower_dt)
        if upper_dt:
            conditions.append("started_at <= %s::timestamptz")
            params.append(upper_dt)
        where_clause = (" WHERE " + " AND ".join(conditions)) if conditions else ""

        # Separate count query (avoids COUNT(*) OVER() forcing full scan on data rows)
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(f"SELECT COUNT(*) AS total_count FROM ingestion_runs{where_clause}", params)
            crow = cur.fetchone() or {"total_count": 0}
            total_count = int(crow.get("total_count") or 0)

        with conn.cursor(row_factory=dict_row) as cur:
            data_sql = f"""
                SELECT id, source, chip_label, started_at, ended_at, status, counters, error_summary
                FROM ingestion_runs{where_clause}
                ORDER BY started_at DESC
                LIMIT %s OFFSET %s
            """
            cur.execute(data_sql, params + [limit, effective_offset])
            rows = cur.fetchall() or []

        items: List[Dict[str, Any]] = []
        # Build normalized counters per run id to match /runs/{id}/details semantics
        source_by_id: Dict[int, str] = {}
        run_ids: List[int] = []
        for rr in rows:
            rid_val = rr.get("id")
            try:
                rid = int(rid_val) if rid_val is not None else None
            except Exception:
                rid = None
            if rid is None:
                continue
            run_ids.append(rid)
            source_by_id[rid] = str(rr.get("source") or "").upper()

        normalized_by_run: Dict[int, Dict[str, int]] = {rid: {"selected": 0, "skipped": 0, "ai_filtered": 0, "existing": 0, "new": 0} for rid in run_ids}
        if run_ids:
            with conn.cursor(row_factory=dict_row) as cur2:
                cur2.execute(
                    """
                    WITH current_items AS (
                        SELECT run_id, yt_video_id
                        FROM home_run_items
                        WHERE run_id = ANY(%s::int[])
                    ),
                    first_seen AS (
                        SELECT DISTINCT ON (h.yt_video_id)
                            h.yt_video_id,
                            h.run_id AS first_run_id
                        FROM home_run_items h
                        WHERE h.yt_video_id IN (SELECT yt_video_id FROM current_items)
                        ORDER BY h.yt_video_id, h.collected_at ASC
                    ),
                    statuses AS (
                        SELECT ci.run_id, ci.yt_video_id, v.status AS video_status
                        FROM current_items ci
                        LEFT JOIN videos v ON v.yt_video_id = ci.yt_video_id
                    )
                    SELECT
                        ci.run_id,
                        COUNT(*) AS total_count,
                        COALESCE(SUM(CASE WHEN fs.first_run_id IS NOT NULL AND fs.first_run_id <> ci.run_id THEN 1 ELSE 0 END), 0) AS existing_count,
                        COALESCE(SUM(CASE WHEN fs.first_run_id = ci.run_id AND s.video_status = 'SELECTED' THEN 1 ELSE 0 END), 0) AS selected_first_count,
                        COALESCE(SUM(CASE WHEN fs.first_run_id = ci.run_id AND s.video_status = 'SKIPPED' THEN 1 ELSE 0 END), 0) AS skipped_first_count,
                        COALESCE(SUM(CASE WHEN fs.first_run_id = ci.run_id AND s.video_status = 'AI_FILTERED' THEN 1 ELSE 0 END), 0) AS ai_filtered_first_count,
                        COALESCE(SUM(CASE WHEN s.video_status = 'SELECTED' THEN 1 ELSE 0 END), 0) AS selected_count,
                        COALESCE(SUM(CASE WHEN s.video_status = 'SKIPPED' THEN 1 ELSE 0 END), 0) AS skipped_count,
                        COALESCE(SUM(CASE WHEN s.video_status = 'AI_FILTERED' THEN 1 ELSE 0 END), 0) AS ai_filtered_count
                    FROM current_items ci
                    LEFT JOIN statuses s ON s.run_id = ci.run_id AND s.yt_video_id = ci.yt_video_id
                    LEFT JOIN first_seen fs ON fs.yt_video_id = ci.yt_video_id
                    GROUP BY ci.run_id
                    """,
                    (run_ids,),
                )
                agg_rows = cur2.fetchall() or []
            for ar in agg_rows:
                try:
                    rid = int(ar.get("run_id"))
                except Exception:
                    continue
                total = int(ar.get("total_count") or 0)
                existing = int(ar.get("existing_count") or 0)
                new_val = max(0, total - existing)
                source_val = source_by_id.get(rid, "")
                sel_first = int(ar.get("selected_first_count") or 0)
                sk_first = int(ar.get("skipped_first_count") or 0)
                ai_first = int(ar.get("ai_filtered_first_count") or 0)
                sel_all = int(ar.get("selected_count") or 0)
                sk_all = int(ar.get("skipped_count") or 0)
                ai_all = int(ar.get("ai_filtered_count") or 0)
                norm = {"existing": existing, "new": new_val, "selected": 0, "skipped": 0, "ai_filtered": 0}
                if source_val in {"HOME", "NEW_TO_YOU"}:
                    norm["selected"] = sel_first
                    norm["skipped"] = max(0, new_val - sel_first)
                    norm["ai_filtered"] = 0
                elif source_val == "AI_FILTERED":
                    # For AI-FILTERED runs, decisions are AI_FILTERED (neither SELECTED nor SKIPPED).
                    # Prefer first-seen AI-FILTERED count from videos.status; if absent, fallback to 'new'.
                    norm["selected"] = 0
                    norm["skipped"] = 0
                    norm["ai_filtered"] = ai_first if ai_first > 0 else new_val
                else:
                    # SUBSCRIPTIONS / KEYWORDS / other: use first-seen-this-run counts only.
                    # Using sel_all / sk_all / ai_all would double-count pre-existing items whose
                    # status was assigned by earlier runs but which were re-seen here.
                    norm["selected"] = sel_first
                    norm["skipped"] = sk_first
                    norm["ai_filtered"] = ai_first
                normalized_by_run[rid] = norm

        # Fallback for runs that don't populate home_run_items (e.g. SUBSCRIPTIONS, KEYWORDS):
        # when aggregation is all-zero, expose the stored counters from ingestion_runs as-is
        # to avoid all-zero output. This matches the detail endpoint's behavior for the same case.
        for rr in rows:
            rid_val = rr.get("id")
            try:
                rid = int(rid_val) if rid_val is not None else None
            except Exception:
                rid = None
            if rid is None:
                continue
            current = normalized_by_run.get(rid, {"selected": 0, "skipped": 0, "ai_filtered": 0, "existing": 0, "new": 0})
            try:
                all_zero = all(int(current.get(k, 0) or 0) == 0 for k in ("selected", "skipped", "ai_filtered", "existing", "new"))
            except Exception:
                all_zero = False
            if not all_zero:
                continue
            counters_src = rr.get("counters") or {}
            try:
                if not isinstance(counters_src, dict):
                    counters_src = dict(counters_src)
            except Exception:
                counters_src = {}
            normalized_by_run[rid] = {
                "existing": int(counters_src.get("existing") or 0),
                # Prefer explicit 'new'; fallback to 'found' when 'new' is absent in historical data
                "new": int((counters_src.get("new") if counters_src.get("new") is not None else counters_src.get("found") or 0) or 0),
                "selected": int(counters_src.get("selected") or 0),
                "skipped": int(counters_src.get("skipped") or 0),
                "ai_filtered": int(counters_src.get("ai_filtered") or 0),
            }

        for r in rows:
            rid_val = r.get("id")
            try:
                rid = int(rid_val) if rid_val is not None else -1
            except Exception:
                rid = -1
            counters_norm = normalized_by_run.get(rid, {"selected": 0, "skipped": 0, "ai_filtered": 0, "existing": 0, "new": 0})
            items.append(
                {
                    "id": r.get("id"),
                    "source": r.get("source"),
                    "chipLabel": r.get("chip_label"),
                    "startedAt": r.get("started_at").isoformat() if r.get("started_at") else None,
                    "endedAt": r.get("ended_at").isoformat() if r.get("ended_at") else None,
                    "status": r.get("status"),
                    "counters": counters_norm,
                    "errorSummary": r.get("error_summary"),
                }
            )

        return {
            "items": items,
            "totalCount": total_count,
            "pagination": {
                "limit": limit,
                "offset": effective_offset,
                "index": (index if index is not None else (effective_offset // limit if limit else 0)),
            },
        }
    finally:
        conn.close()


@router.get("/runs/{run_id}/details")
def get_run_details(
    run_id: int,
    request: Request,
    limit: int = Query(500, ge=1, le=2000),
    offset: int = Query(0, ge=0),
    sortBy: Optional[str] = Query(None, description="Sort by: rank|status|existing"),
    sortOrder: Optional[str] = Query("desc", description="asc|desc"),
    status: Optional[str] = Query(None, description="Filter items: selected|skipped|ai_filtered|existing|all"),
    selectedOnly: Optional[bool] = Query(None, description="Deprecated; when true, only SELECTED items"),
    auth: None = Depends(require_auth),
):
    """
    Return job details for a specific ingestion run:
      - list of all videos in the run (from home_run_items)
      - status per video: NEW (first time seen in mapping table) | EXISTING
      - repeatedCount: number of times this video appeared across all runs (from home_run_items)
      - repeatedRuns: runs where this video appeared (runId, source, startedAt)
      - video details (title, channel, publishedAt, durationSec, thumbnailUrl, watchUrl)

    Notes:
    - All "new/existing" and repetition analytics are computed from home_run_items (not from videos).
    - If the run has no mapped items in home_run_items, items will be an empty list.
    """
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            # Validate/run metadata
            cur.execute(
                """
                SELECT id, source, started_at, ended_at, status, counters, error_summary
                FROM ingestion_runs
                WHERE id = %s
                LIMIT 1
                """,
                (run_id,),
            )
            run_row = cur.fetchone()
            if not run_row:
                raise HTTPException(status_code=404, detail={"error": "Run not found"})

            # Total items in this run (from mapping table)
            cur.execute("SELECT COUNT(*) AS cnt FROM home_run_items WHERE run_id = %s", (run_id,))
            crow = cur.fetchone() or {"cnt": 0}
            total_count = int(crow.get("cnt") or 0)

            if total_count == 0:
                started_at = run_row.get("started_at")
                ended_at = run_row.get("ended_at")
                try:
                    started_iso = started_at.isoformat() if started_at else None
                except Exception:
                    started_iso = str(started_at) if started_at is not None else None
                try:
                    ended_iso = ended_at.isoformat() if ended_at else None
                except Exception:
                    ended_iso = str(ended_at) if ended_at is not None else None

                # Special fallback: For KEYWORDS / SUBSCRIPTIONS runs with no mapping rows, return videos
                # created during the run window as synthetic items so the UI can display results.
                source_val0 = str(run_row.get("source") or "").upper()
                if source_val0 in {"KEYWORDS", "SUBSCRIPTIONS"} and started_at:
                    feed_type_val = "SUBSCRIPTION" if source_val0 == "SUBSCRIPTIONS" else "KEYWORD"

                    # Compute the window upper bound for the run's post-scrape processing.
                    # The scrape ends at `ended_at` but Round 1/2/3 (LLM + RapidAPI + multi-signal)
                    # keep updating the videos AFTER scrape-end. We need to include those updates.
                    # Upper bound precedence:
                    #   1. next run's started_at (exclusive boundary — never overlap with subsequent runs)
                    #   2. ended_at + 30 minutes (typical post-scrape processing ceiling)
                    #   3. started_at + 2 hours (worst-case fallback when run has no ended_at)
                    from datetime import timedelta as _td
                    next_run_start = None
                    try:
                        with conn.cursor(row_factory=dict_row) as cur_next:
                            cur_next.execute(
                                """
                                SELECT MIN(started_at) AS next_start
                                FROM ingestion_runs
                                WHERE source = %s AND started_at > %s
                                """,
                                (source_val0, started_at),
                            )
                            nr = cur_next.fetchone() or {}
                            next_run_start = nr.get("next_start")
                    except Exception:
                        next_run_start = None

                    # Use ended_at as upper bound (with buffer for clock skew).
                    # Fall back to next run's started_at, then started_at + 2h.
                    if ended_at:
                        upper_bound = ended_at + _td(seconds=60)  # small buffer for clock skew
                    elif next_run_start:
                        upper_bound = next_run_start
                    else:
                        upper_bound = started_at + _td(hours=2)
                    # If next run started BEFORE our computed upper, use that as hard cap
                    if next_run_start and next_run_start < upper_bound:
                        upper_bound = next_run_start

                    # Filter by created_at only — captures NEW videos inserted during the scrape.
                    # (updated_at gets bumped by post-scrape LLM/multi-signal processing, which leaks
                    # unrelated videos updated during those background tasks.)
                    time_col = "v.created_at"
                    where_clauses = [
                        f"v.feed_type = '{feed_type_val}'",
                        f"{time_col} >= %s",
                        f"{time_col} <= %s",
                    ]
                    params_kw: List[Any] = [started_at, upper_bound]

                    # Apply optional status filter for SELECTED/SKIPPED/AI_FILTERED; 'EXISTING' not applicable here
                    status_norm = (normalize_query_value(status) or "").upper() if status is not None else ""
                    if status_norm in {"SELECTED", "SKIPPED", "AI_FILTERED"}:
                        where_clauses.append("v.status = %s::video_status")
                        params_kw.append(status_norm)

                    # Sorting
                    sort_by_norm = normalize_query_value(sortBy)
                    sort_dir_norm = normalize_query_value(sortOrder)
                    sort_dir = "DESC" if (sort_dir_norm or "desc").lower() not in {"asc"} else "ASC"
                    if sort_by_norm and sort_by_norm.lower() == "status":
                        order_clause_kw = f"v.status {sort_dir}, {time_col} DESC, v.yt_video_id"
                    elif sort_by_norm and sort_by_norm.lower() == "existing":
                        order_clause_kw = f"{time_col} DESC, v.yt_video_id"
                    else:
                        order_clause_kw = f"{time_col} DESC, v.yt_video_id"

                    # Count total
                    with conn.cursor(row_factory=dict_row) as cur_kw_cnt:
                        cur_kw_cnt.execute(
                            f"""
                            SELECT COUNT(*) AS cnt
                            FROM videos v
                            WHERE {' AND '.join(where_clauses)}
                            """,
                            params_kw,
                        )
                        crow2 = cur_kw_cnt.fetchone() or {"cnt": 0}
                        total_kw = int(crow2.get("cnt") or 0)

                    items_kw: List[Dict[str, Any]] = []
                    if total_kw > 0:
                        with conn.cursor(row_factory=dict_row) as cur_kw:
                            cur_kw.execute(
                                f"""
                                SELECT
                                    v.yt_video_id,
                                    v.title,
                                    v.yt_channel_id,
                                    c.name AS channel_name,
                                    v.published_at,
                                    v.duration_sec,
                                    v.thumbnail_url,
                                    v.watch_url,
                                    v.status AS video_status,
                                    v.relevance_score,
                                    v.relevance_rationale,
                                    v.skip_reason,
                                    v.reason,
                                    v.created_at
                                FROM videos v
                                LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                                WHERE {' AND '.join(where_clauses)}
                                ORDER BY {order_clause_kw}
                                LIMIT %s OFFSET %s
                                """,
                                params_kw + [limit, offset],
                            )
                            rows_kw = cur_kw.fetchall() or []
                        for r in rows_kw:
                            created_at_kw = r.get("created_at")
                            published_at_kw = r.get("published_at")
                            try:
                                created_iso_kw = created_at_kw.isoformat() if created_at_kw else None
                            except Exception:
                                created_iso_kw = str(created_at_kw) if created_at_kw is not None else None
                            try:
                                published_iso_kw = published_at_kw.isoformat() if published_at_kw else None
                            except Exception:
                                published_iso_kw = str(published_at_kw) if published_at_kw is not None else None

                            vstat = str(r.get("video_status") or "").upper()
                            select_reason = r.get("reason")
                            skip_reason = r.get("skip_reason")
                            reason_value = select_reason if vstat == "SELECTED" else (skip_reason if vstat == "SKIPPED" else None)
                            reason_type = ("SELECTED" if vstat == "SELECTED" else ("SKIPPED" if vstat == "SKIPPED" else None))

                            items_kw.append(
                                {
                                    "videoId": r.get("yt_video_id"),
                                    "title": r.get("title"),
                                    "channel": {
                                        "id": r.get("yt_channel_id"),
                                        "name": r.get("channel_name"),
                                    },
                                    "rankPosition": None,
                                    "isShort": False,
                                    "collectedAt": created_iso_kw,
                                    "status": vstat,
                                    "repeatedCount": 0,
                                    "repeatedRuns": [],
                                    "publishedAt": published_iso_kw,
                                    "durationSec": r.get("duration_sec"),
                                    "relevanceScore": (float(r["relevance_score"]) if r.get("relevance_score") is not None else None),
                                    "relevanceRationale": r.get("relevance_rationale"),
                                    "thumbnailUrl": r.get("thumbnail_url"),
                                    "watchUrl": r.get("watch_url"),
                                    "engagementTag": None,
                                    "skipReason": skip_reason,
                                    "selectReason": select_reason,
                                    "reason": reason_value,
                                    "reasonType": reason_type,
                                    "firstSeen": {
                                        "runId": run_id,
                                        "startedAt": started_iso,
                                    },
                                }
                            )

                    # Counters normalization: ensure required keys are present
                    counters_zero = run_row.get("counters") or {}
                    try:
                        if not isinstance(counters_zero, dict):
                            counters_zero = dict(counters_zero)
                    except Exception:
                        counters_zero = {}
                    counters_zero.setdefault("selected", 0)
                    counters_zero.setdefault("skipped", 0)
                    counters_zero.setdefault("existing", 0)
                    counters_zero.setdefault("ai_filtered", 0)
                    try:
                        counters_zero.pop("updated", None)
                        counters_zero.pop("persisted", None)
                    except Exception:
                        pass

                    return {
                        "run": {
                            "id": run_row.get("id"),
                            "source": run_row.get("source"),
                            "startedAt": started_iso,
                            "endedAt": ended_iso,
                            "status": run_row.get("status"),
                            "counters": counters_zero,
                            "errorSummary": run_row.get("error_summary"),
                            "itemsCount": total_kw,
                        },
                        "items": items_kw,
                        "totalCount": total_kw,
                        "pagination": {"limit": limit, "offset": offset, "index": (offset // limit if limit else 0)},
                    }

                # Default empty when no mapping and not a KEYWORDS source
                counters_zero = run_row.get("counters") or {}
                try:
                    if not isinstance(counters_zero, dict):
                        counters_zero = dict(counters_zero)
                except Exception:
                    counters_zero = {}
                counters_zero.setdefault("selected", 0)
                counters_zero.setdefault("skipped", 0)
                counters_zero.setdefault("existing", 0)
                counters_zero.setdefault("ai_filtered", 0)
                try:
                    counters_zero.pop("updated", None)
                    counters_zero.pop("persisted", None)
                except Exception:
                    pass

                return {
                    "run": {
                        "id": run_row.get("id"),
                        "source": run_row.get("source"),
                        "startedAt": started_iso,
                        "endedAt": ended_iso,
                        "status": run_row.get("status"),
                        "counters": counters_zero,
                        "errorSummary": run_row.get("error_summary"),
                        "itemsCount": 0,
                    },
                    "items": [],
                    "totalCount": 0,
                    "pagination": {"limit": limit, "offset": offset, "index": (offset // limit if limit else 0)},
                }

            # Fetch current run items + repetition analytics from home_run_items (the "new" table)
            # Optional sorting controls
            sort_by_norm = normalize_query_value(sortBy)
            sort_dir_norm = normalize_query_value(sortOrder)
            sort_dir = "DESC" if (sort_dir_norm or "desc").lower() not in {"asc"} else "ASC"

            # Build ORDER BY clause safely from a fixed set of options
            if sort_by_norm and sort_by_norm.lower() == "status":
                if sort_dir == "DESC":
                    # DESC: SELECTED -> AI_FILTERED -> SKIPPED -> NEW -> EXISTING
                    order_clause = "CASE computed_status WHEN 'SELECTED' THEN 1 WHEN 'AI_FILTERED' THEN 2 WHEN 'SKIPPED' THEN 3 WHEN 'NEW' THEN 4 WHEN 'EXISTING' THEN 5 ELSE 6 END, rank_position NULLS LAST, yt_video_id"
                else:
                    # ASC: EXISTING -> NEW -> SKIPPED -> AI_FILTERED -> SELECTED
                    order_clause = "CASE computed_status WHEN 'EXISTING' THEN 1 WHEN 'NEW' THEN 2 WHEN 'SKIPPED' THEN 3 WHEN 'AI_FILTERED' THEN 4 WHEN 'SELECTED' THEN 5 ELSE 6 END, rank_position NULLS LAST, yt_video_id"
            elif sort_by_norm and sort_by_norm.lower() == "existing":
                # existing ASC -> new/selected/skipped first (0), existing last (1); DESC reverses
                order_clause = f"CASE WHEN computed_status = 'EXISTING' THEN 1 ELSE 0 END {sort_dir}, rank_position NULLS LAST, yt_video_id"
            else:
                # Default: preserve original ordering by rank position
                order_clause = "rank_position NULLS LAST, yt_video_id"

            # Determine filter: selected|skipped|existing|all
            status_norm = (normalize_query_value(status) or "").lower() if status is not None else ""
            filter_token: Optional[str] = None
            if selectedOnly is True:
                filter_token = "SELECTED"
            elif status_norm in {"selected", "skipped", "ai_filtered", "existing"}:
                filter_token = status_norm.upper()

            base_sql = f"""
                WITH current_items AS (
                    SELECT h.yt_video_id, h.rank_position, h.is_short, h.collected_at
                    FROM home_run_items h
                    WHERE h.run_id = %s
                ),
                counts AS (
                    SELECT h.yt_video_id, COUNT(*) AS repeated_count
                    FROM home_run_items h
                    WHERE h.yt_video_id IN (SELECT yt_video_id FROM current_items)
                    GROUP BY h.yt_video_id
                ),
                first_seen AS (
                    SELECT DISTINCT ON (h.yt_video_id)
                        h.yt_video_id,
                        h.run_id AS first_run_id,
                        ing.started_at AS first_started_at
                    FROM home_run_items h
                    JOIN ingestion_runs ing ON ing.id = h.run_id
                    WHERE h.yt_video_id IN (SELECT yt_video_id FROM current_items)
                    ORDER BY h.yt_video_id, ing.started_at ASC, h.collected_at ASC
                ),
                runs_agg AS (
                    SELECT h.yt_video_id,
                           json_agg(
                             json_build_object(
                               'runId', ing.id,
                               'source', ing.source,
                               'startedAt', ing.started_at
                             )
                             ORDER BY ing.started_at DESC
                           ) AS runs
                    FROM home_run_items h
                    JOIN ingestion_runs ing ON ing.id = h.run_id
                    WHERE h.yt_video_id IN (SELECT yt_video_id FROM current_items)
                    GROUP BY h.yt_video_id
                ),
                base AS (
                    SELECT
                      ci.yt_video_id,
                      ci.rank_position,
                      ci.is_short,
                      ci.collected_at,
                      v.title,
                      v.yt_channel_id,
                      c.name AS channel_name,
                      v.published_at,
                      v.duration_sec,
                      v.thumbnail_url,
                      v.watch_url,
                      v.status AS video_status,
                      v.relevance_score,
                      v.relevance_rationale AS relevance_rationale,
                      v.skip_reason AS skip_reason,
                      v.reason AS select_reason,
                      v.engagement_tag AS engagement_tag,
                      CASE
                        WHEN fs.first_run_id = %s THEN
                          CASE
                            WHEN v.status IN ('SELECTED','SKIPPED','AI_FILTERED') THEN v.status::text
                            ELSE CASE WHEN %s::text = 'AI_FILTERED' THEN 'AI_FILTERED' ELSE 'NEW' END
                          END
                        ELSE 'EXISTING'
                      END AS computed_status,
                      cnt.repeated_count,
                      fs.first_run_id,
                      fs.first_started_at,
                      ra.runs
                    FROM current_items ci
                    LEFT JOIN videos v ON v.yt_video_id = ci.yt_video_id
                    LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                    LEFT JOIN counts cnt ON cnt.yt_video_id = ci.yt_video_id
                    LEFT JOIN first_seen fs ON fs.yt_video_id = ci.yt_video_id
                    LEFT JOIN runs_agg ra ON ra.yt_video_id = ci.yt_video_id
                )
                SELECT *
                FROM base
            """
            where_clause = " WHERE computed_status = %s" if filter_token else ""
            sql = base_sql + where_clause + f" ORDER BY {order_clause} LIMIT %s OFFSET %s"
            source_val = str(run_row.get("source") or "").upper()
            params: List[Any] = [run_id, run_id, source_val]
            if filter_token:
                params.append(filter_token)
            params.extend([limit, offset])
            cur.execute(sql, params)
            rows = cur.fetchall() or []

        # Build response items
        items: List[Dict[str, Any]] = []
        # Totals across the run; will be filled by a separate summary query (not page-limited)
        selected_total: int = 0
        skipped_total: int = 0
        existing_total: int = 0
        ai_filtered_total: int = 0
        ai_filtered_first_total: int = 0

        # Safety filter to enforce status filter even if SQL-level filter is bypassed
        working_rows = rows
        try:
            if filter_token:
                working_rows = [rr for rr in rows if str(rr.get("computed_status") or "") == filter_token]
        except Exception:
            working_rows = rows

        for r in working_rows:
            collected_at = r.get("collected_at")
            published_at = r.get("published_at")
            first_started_at = r.get("first_started_at")

            try:
                collected_iso = collected_at.isoformat() if collected_at else None
            except Exception:
                collected_iso = str(collected_at) if collected_at is not None else None

            try:
                published_iso = published_at.isoformat() if published_at else None
            except Exception:
                published_iso = str(published_at) if published_at is not None else None

            try:
                first_started_iso = first_started_at.isoformat() if first_started_at else None
            except Exception:
                first_started_iso = str(first_started_at) if first_started_at is not None else None

            # Normalize runs aggregation into API-friendly list
            runs_val = r.get("runs")
            repeated_runs: List[Dict[str, Any]] = []
            if isinstance(runs_val, str):
                # If driver returned JSON as string, try to decode
                try:
                    import json as _json
                    runs_val = _json.loads(runs_val)
                except Exception:
                    runs_val = None
            if isinstance(runs_val, list):
                for it in runs_val:
                    if not isinstance(it, dict):
                        continue
                    rid = it.get("runId")
                    src = it.get("source")
                    st = it.get("startedAt")
                    if st is not None:
                        try:
                            # If driver returned as datetime, convert; else leave string
                            st_iso = st.isoformat() if hasattr(st, "isoformat") else str(st)
                        except Exception:
                            st_iso = str(st)
                    else:
                        st_iso = None
                    repeated_runs.append({"runId": rid, "source": src, "startedAt": st_iso})

            repeated_count = int(r.get("repeated_count") or 0)
            is_new = (r.get("first_run_id") == run_id)
            status_token = "NEW" if is_new else "EXISTING"
            # Prefer DB-computed status when available
            try:
                cs = str(r.get("computed_status") or "")
                if cs:
                    status_token = cs
            except Exception:
                pass
            # For items first seen in this run, expose LLM decision status if available
            if is_new:
                vstat = str(r.get("video_status") or "").upper()
                if vstat in {"SELECTED", "SKIPPED", "AI_FILTERED"}:
                    status_token = vstat

            select_reason = r.get("select_reason")
            skip_reason = r.get("skip_reason")
            reason_value = select_reason if status_token == "SELECTED" else (skip_reason if status_token == "SKIPPED" else None)
            reason_type = ("SELECTED" if status_token == "SELECTED" else ("SKIPPED" if status_token == "SKIPPED" else None))

            items.append(
                {
                    "videoId": r.get("yt_video_id"),
                    "title": r.get("title"),
                    "channel": {
                        "id": r.get("yt_channel_id"),
                        "name": r.get("channel_name"),
                    },
                    "rankPosition": r.get("rank_position"),
                    "isShort": bool(r.get("is_short")),
                    "collectedAt": collected_iso,
                    "status": status_token,  # EXISTING or SELECTED/SKIPPED if first-seen in this run; otherwise NEW
                    "repeatedCount": repeated_count,  # count across all runs (from home_run_items)
                    "repeatedRuns": repeated_runs,    # list of runs where this video appeared
                    "publishedAt": published_iso,
                    "durationSec": r.get("duration_sec"),
                    "relevanceScore": (float(r["relevance_score"]) if r.get("relevance_score") is not None else None),
                    "relevanceRationale": r.get("relevance_rationale"),
                    "thumbnailUrl": r.get("thumbnail_url"),
                    "watchUrl": r.get("watch_url"),
                    "engagementTag": r.get("engagement_tag"),
                    "skipReason": skip_reason,
                    "selectReason": select_reason,
                    "reason": reason_value,
                    "reasonType": reason_type,
                    # First seen metadata (useful for debugging)
                    "firstSeen": {
                        "runId": r.get("first_run_id"),
                        "startedAt": first_started_iso,
                    },
                }
            )

        # Compute totals across ALL items for this run (not just current page) for selected/skipped/existing
        try:
            with conn.cursor(row_factory=dict_row) as cur2:
                cur2.execute(
                    """
                    WITH current_items AS (
                        SELECT h.yt_video_id
                        FROM home_run_items h
                        WHERE h.run_id = %s
                    ),
                    first_seen AS (
                        SELECT DISTINCT ON (h.yt_video_id)
                            h.yt_video_id,
                            h.run_id AS first_run_id
                        FROM home_run_items h
                        JOIN ingestion_runs ing ON ing.id = h.run_id
                        WHERE h.yt_video_id IN (SELECT yt_video_id FROM current_items)
                        ORDER BY h.yt_video_id, ing.started_at ASC, h.collected_at ASC
                    )
                    SELECT
                        COALESCE(SUM(CASE WHEN v.status = 'SELECTED' THEN 1 ELSE 0 END), 0) AS selected_count,
                        COALESCE(SUM(CASE WHEN v.status = 'SKIPPED' THEN 1 ELSE 0 END), 0) AS skipped_count,
                        COALESCE(SUM(CASE WHEN v.status = 'AI_FILTERED' THEN 1 ELSE 0 END), 0) AS ai_filtered_count,
                        COALESCE(SUM(CASE WHEN fs.first_run_id IS NOT NULL AND fs.first_run_id <> %s THEN 1 ELSE 0 END), 0) AS existing_count,
                        COALESCE(SUM(CASE WHEN fs.first_run_id = %s AND v.status = 'SELECTED' THEN 1 ELSE 0 END), 0) AS selected_first_count,
                        COALESCE(SUM(CASE WHEN fs.first_run_id = %s AND v.status = 'SKIPPED' THEN 1 ELSE 0 END), 0) AS skipped_first_count,
                        COALESCE(SUM(CASE WHEN fs.first_run_id = %s AND v.status = 'AI_FILTERED' THEN 1 ELSE 0 END), 0) AS ai_filtered_first_count
                    FROM current_items ci
                    LEFT JOIN videos v ON v.yt_video_id = ci.yt_video_id
                    LEFT JOIN first_seen fs ON fs.yt_video_id = ci.yt_video_id
                    """,
                    (run_id, run_id, run_id, run_id, run_id),
                )
                srow = cur2.fetchone() or {}
                selected_total = int(srow.get("selected_count") or 0)
                skipped_total = int(srow.get("skipped_count") or 0)
                ai_filtered_total = int(srow.get("ai_filtered_count") or 0)
                existing_total = int(srow.get("existing_count") or 0)
                selected_first_total = int(srow.get("selected_first_count") or 0)
                skipped_first_total = int(srow.get("skipped_first_count") or 0)
                ai_filtered_first_total = int(srow.get("ai_filtered_first_count") or 0)
        except Exception:
            # Keep defaults if summary computation fails
            pass

        # Run metadata
        started_at = run_row.get("started_at")
        ended_at = run_row.get("ended_at")
        try:
            started_iso = started_at.isoformat() if started_at else None
        except Exception:
            started_iso = str(started_at) if started_at is not None else None
        try:
            ended_iso = ended_at.isoformat() if ended_at else None
        except Exception:
            ended_iso = str(ended_at) if ended_at is not None else None

        # Attach latest screenshot link from logs/screenshots (best-effort)
        screenshot_url: Optional[str] = None
        try:
            from pathlib import Path as _Path
            shots = _Path("logs/screenshots")
            if shots.exists():
                # Prefer files prefixed by run source (HOME / AI_FILTERED), else fallback to any PNG
                prefix = str(run_row.get("source") or "").strip().upper() or "HOME"
                candidates = sorted(shots.glob(f"{prefix}_*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
                if not candidates:
                    candidates = sorted(shots.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
                if candidates:
                    # Build absolute URL
                    try:
                        screenshot_url = str(request.url_for("screenshots", path=candidates[0].name))
                    except Exception:
                        base = str(request.base_url).rstrip("/")
                        screenshot_url = f"{base}/screenshots/{candidates[0].name}"
        except Exception:
            screenshot_url = None

        # Merge/augment run.counters with derived values for this run (use full-run totals, not page-limited)
        source_val = str(run_row.get("source") or "").upper()
        counters_out = run_row.get("counters") or {}
        try:
            if not isinstance(counters_out, dict):
                counters_out = dict(counters_out)
        except Exception:
            counters_out = {}

        # existing: computed from home_run_items chronology (first_run_id != this run)
        counters_out["existing"] = existing_total

        if source_val in {"HOME", "NEW_TO_YOU", "AI_FILTERED"}:
            # For HOME-like runs (HOME/NEW_TO_YOU), new = first-seen this run (system-wide NEW)
            try:
                _tc = int(total_count)
            except Exception:
                _tc = total_count
            new_derived = max(0, _tc - existing_total)
            counters_out["new"] = new_derived

            if source_val == "AI_FILTERED":
                # For AI_FILTERED feed, treat decisions as AI_FILTERED (neither SELECTED nor SKIPPED)
                counters_out["ai_filtered"] = ai_filtered_first_total
                counters_out["selected"] = 0
                counters_out["skipped"] = 0
            else:
                # Classic HOME-like: expose LLM decisions for first-seen items (HOME, NEW_TO_YOU)
                counters_out["selected"] = selected_first_total
                counters_out["skipped"] = max(0, new_derived - selected_first_total)
        else:
            # Other sources (SUBSCRIPTIONS / KEYWORDS): count ONLY items that became
            # SELECTED/SKIPPED in THIS run (first_run_id = this run).
            # Using selected_total / skipped_total would double-count pre-existing
            # items whose status was set by earlier runs but which were re-seen here.
            counters_out["selected"] = selected_first_total
            counters_out["skipped"] = skipped_first_total

        # Remove unwanted keys from output for clarity
        try:
            counters_out.pop("updated", None)
            counters_out.pop("persisted", None)
        except Exception:
            pass

        return {
            "run": {
                "id": run_row.get("id"),
                "source": run_row.get("source"),
                "startedAt": started_iso,
                "endedAt": ended_iso,
                "status": run_row.get("status"),
                "counters": counters_out,
                "errorSummary": run_row.get("error_summary"),
                "itemsCount": total_count,
                "screenshotUrl": screenshot_url,
            },
            "items": items,
            "totalCount": total_count,
            "pagination": {"limit": limit, "offset": offset, "index": (offset // limit if limit else 0)},
        }
    finally:
        conn.close()

@router.post("/jobs/reload-schedule")
def reload_schedule(current_user: AuthenticatedUser = Depends(require_auth)):
    """
    Reload scheduler jobs from config + DB settings without restarting the server.
    Admin-only endpoint. Returns summary: { ok, removed, registered, timezone }.
    """
    # Require admin or super_admin
    role = (getattr(current_user, "role", None) or "").lower()
    if role not in {"admin", "super_admin"}:
        raise HTTPException(
            status_code=403,
            detail={"error": "Admin privileges required"},
        )
    try:
        # Lazy import to avoid circular import at module import time
        from src.internal_api import _reload_scheduler_jobs_internal  # type: ignore
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail={"error": f"Scheduler control unavailable: {exc}"},
        )
    result = _reload_scheduler_jobs_internal()
    if not result.get("ok"):
        raise HTTPException(
            status_code=503,
            detail={"error": result.get("error") or "Scheduler not running"},
        )
    return result
