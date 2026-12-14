import os
import json
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status

from src.api.utils import API_PREFIX, get_db_connection, require_auth
from src.auth_service import AuthenticatedUser
from src.services.rapidapi_client import RapidAPIClient
from src.agents.home_recommendation_selection_agent import (
    call_llm as home_call_llm,  # unified Home-selection LLM caller
    normalize_decision_with_score as _norm_decision_with_score,
)
from src.agents.video_selection_agent import (
    _sanitize_video_id_token,  # reuse existing sanitizer for defensive ID cleanup
)
from src.storage import PostgresStorage

logger = logging.getLogger("yt.api.admin.selection")

router = APIRouter(prefix=f"{API_PREFIX}/admin/selection", tags=["admin.selection"])  # admin_selection_router


def _require_admin(user: AuthenticatedUser) -> None:
    role = (user.role or "").lower() if user else ""
    if role not in {"admin", "super_admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"error": "Admin privileges required"})


def _to_short_text(value: Optional[str], *, max_chars: int = 1200) -> Optional[str]:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    if len(s) <= max_chars:
        return s
    return s[: max(0, max_chars - 3)] + "..."


def _load_home_selection_prompt() -> str:
    """Load prompts/home_selection_prompt.txt relative to repository root."""
    base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
    path = os.path.join(base_dir, "prompts", "home_selection_prompt.txt")
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _build_llm_items(
    rows: List[Dict[str, Any]],
    rapid_results: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    Construct the minimal payload the selection prompt expects, enriching description
    from RapidAPI when DB description is empty.
    Each item schema expected by prompts/selection_prompt.txt:
      { yt_video_id, title, description, language, duration_sec }
    """
    # Rapid results are aligned to requested order; map by video_id for safety
    rmap: Dict[str, Dict[str, Any]] = {}
    for r in rapid_results:
        vid = str(r.get("video_id") or r.get("videoId") or "").strip()
        if vid:
            rmap[vid] = r

    items: List[Dict[str, Any]] = []
    for row in rows:
        vid = str(row.get("yt_video_id") or "").strip()
        title = row.get("title")
        description = (row.get("description") or "").strip()
        if not description:
            # Try to enrich from RapidAPI response structure
            rr = rmap.get(vid, {})
            data = rr.get("data") if isinstance(rr, dict) else None
            if isinstance(data, dict):
                # Common fields seen from yt-api.p.rapidapi.com endpoints
                # Prefer top-level description or inside videoDetails/snippet style structures
                cand: Optional[str] = None
                for key in ("description",):
                    if isinstance(data.get(key), str) and data.get(key).strip():
                        cand = data.get(key)
                        break
                if cand is None:
                    # nested candidates
                    vd = data.get("videoDetails") if isinstance(data.get("videoDetails"), dict) else None
                    if vd and isinstance(vd.get("shortDescription"), str) and vd.get("shortDescription").strip():
                        cand = vd.get("shortDescription")
                    elif vd and isinstance(vd.get("description"), str) and vd.get("description").strip():
                        cand = vd.get("description")
                    else:
                        sn = data.get("snippet") if isinstance(data.get("snippet"), dict) else None
                        if sn and isinstance(sn.get("description"), str) and sn.get("description").strip():
                            cand = sn.get("description")
                description = _to_short_text(cand) or ""

        items.append(
            {
                "videoId": vid,  # for prompts expecting camelCase id
                "yt_video_id": vid,
                "title": title,
                "description": description or None,
                "language": row.get("language"),
                "duration_sec": row.get("duration_sec"),  # legacy/snake
                "durationSec": row.get("duration_sec"),   # prompt-friendly camelCase
            }
        )
    return items


@router.post("/run", status_code=200)
def run_selection_from_new(current_user: AuthenticatedUser = Depends(require_auth)):
    """
    Admin-only trigger to process NEW videos lacking description in fixed-size batches.
    Behavior:
      - Batch size is fixed at 40 (not configurable via API).
      - Loop: fetch next 40 rows (status='NEW' AND empty description) ordered by id ASC.
      - For each batch: enrich via RapidAPI, call selection LLM, update DB with SELECTED/SKIPPED.
      - Repeat until no qualifying rows remain.
    """
    _require_admin(current_user)

    # Prepare dependencies
    client = RapidAPIClient()
    # Use the home-selection prompt as requested
    prompt = _load_home_selection_prompt()

    conn = get_db_connection()
    total_processed = 0
    total_selected = 0
    total_skipped = 0
    executed_batches = 0
    BATCH_SIZE = 20

    try:
        while True:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, yt_video_id, title, description, language, duration_sec
                    FROM public.videos
                    WHERE status = 'NEW'
                      AND (description IS NULL OR btrim(description) = '')
                    ORDER BY id ASC
                    LIMIT %s
                    """,
                    (BATCH_SIZE,),
                )
                rows = cur.fetchall() or []

            if not rows:
                try:
                    logger.info("batch done - no NEW rows with empty description remaining")
                except Exception:
                    pass
                break

            # Extract video ids and fetch RapidAPI metadata (sequential sync; small batches)
            video_ids = [str(r[1] if isinstance(r, (list, tuple)) else r.get("yt_video_id")) for r in rows]
            try:
                logger.info("batch size - %d", len(video_ids))
            except Exception:
                pass
            rapid_results = client.fetch_videos_details_sync(video_ids)
            try:
                logger.info("rapid api called - %d", len(video_ids))
            except Exception:
                pass

            # Normalize row mapping to dicts for the builder
            norm_rows: List[Dict[str, Any]] = []
            for r in rows:
                if isinstance(r, dict):
                    norm_rows.append(r)
                else:
                    # tuple/list order from SELECT above
                    norm_rows.append(
                        {
                            "id": r[0],
                            "yt_video_id": r[1],
                            "title": r[2],
                            "description": r[3],
                            "language": r[4],
                            "duration_sec": r[5],
                        }
                    )

            llm_items = _build_llm_items(norm_rows, rapid_results)

            # Persist enriched descriptions first (if currently empty), regardless of LLM outcome
            updated_desc = 0
            with conn.cursor() as cur:
                for it in llm_items:
                    vid = (it.get("yt_video_id") or "").strip()
                    desc = (it.get("description") or "").strip()
                    if not vid or not desc:
                        continue
                    cur.execute(
                        """
                        UPDATE public.videos
                        SET description = %s,
                            updated_at = NOW()
                        WHERE yt_video_id = %s
                          AND (description IS NULL OR btrim(description) = '')
                        """,
                        (desc, vid),
                    )
                    try:
                        if getattr(cur, "rowcount", 0) > 0:
                            updated_desc += 1
                    except Exception:
                        pass
            conn.commit()

            # Feature flag to enable/disable LLM selection (default: enabled)
            llm_enabled = os.getenv("SELECTION_LLM_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}

            if not llm_enabled:
                total_processed += len(norm_rows)
                executed_batches += 1
                try:
                    logger.info("llm agent skipped (disabled)")
                    logger.info("inserted to db - descriptions=%d", updated_desc)
                except Exception:
                    pass
                # Continue with next batch without changing status
                continue

            # Call LLM when enabled (use Home-selection agent + prompt)
            try:
                logger.info("llm agent called (home-selection)")
            except Exception:
                pass
            decisions = home_call_llm(prompt, llm_items) or []

            decided_ids = 0
            selected_in_batch = 0
            skipped_in_batch = 0

            # Build index of batch by yt_video_id for existence checks
            batch_ids = {it.get("yt_video_id") for it in llm_items}

            # Use unified Home-selection normalizer + saver so reasons are always sentences
            updates_with_score: List[tuple] = []
            for dec in decisions:
                raw_id = dec.get("videoId") or dec.get("video_id")
                if not raw_id:
                    continue
                vid = _sanitize_video_id_token(str(raw_id))
                if vid not in batch_ids:
                    continue
                parsed = _norm_decision_with_score(dec)
                if not parsed:
                    continue
                p_vid, p_status, p_skip, p_select, p_rationale, p_score = parsed
                if p_vid != vid:
                    # Maintain sanitized id for DB match
                    p_vid = vid
                updates_with_score.append((p_vid, p_status, p_skip, p_select, p_score, p_rationale))
                decided_ids += 1
                if p_status == "SELECTED":
                    selected_in_batch += 1
                elif p_status == "SKIPPED":
                    skipped_in_batch += 1

            if updates_with_score:
                try:
                    dsn = os.getenv("POSTGRES_URL")
                    storage = PostgresStorage(dsn)  # type: ignore[arg-type]
                    try:
                        storage.update_video_selection_with_score(updates_with_score)
                    finally:
                        storage.close()
                except Exception:
                    # As a safety net, do not break the batch on saver errors
                    logger.exception("Failed to apply selection updates via unified saver")

            total_processed += len(norm_rows)
            total_selected += selected_in_batch
            total_skipped += skipped_in_batch
            executed_batches += 1
            try:
                logger.info(
                    "inserted to db - descriptions=%d decided=%d selected=%d skipped=%d",
                    updated_desc,
                    decided_ids,
                    selected_in_batch,
                    skipped_in_batch,
                )
            except Exception:
                pass

        return {
            "ok": True,
            "batches": executed_batches,
            "processed": total_processed,
            "selected": total_selected,
            "skipped": total_skipped,
        }
    finally:
        try:
            conn.close()
        except Exception:
            pass
