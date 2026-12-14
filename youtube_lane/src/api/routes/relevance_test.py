import os
import re
import json
import logging
from pathlib import Path
from typing import Optional, Any, Dict, List
from urllib.parse import urlparse, parse_qs
from datetime import date, timedelta, datetime, timezone

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, status
from pydantic import BaseModel

from src.api.utils import API_PREFIX, require_auth
from src.agents.home_recommendation_selection_agent import call_llm as home_call_llm
try:
    from src.settings_provider import get_secret
except Exception:
    get_secret = lambda key, default=None: os.getenv(key, default)

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent  # src/api/routes/ → project root

# Module logger (console)
LOGGER = logging.getLogger("yt.api.relevance_test")

_REL_S3_ATTEMPTED = False  # ensure S3 upload of yesterday's daily log is attempted once per process

router = APIRouter(prefix=f"{API_PREFIX}/relevance", tags=["relevance"])

def _load_test_prompt() -> str:
    """
    Load only the test prompt for this API (does not affect other modules).
    """
    p = ROOT_DIR / "prompts" / "home_selection_test.txt"
    return p.read_text(encoding="utf-8")


class RelevanceTestRequest(BaseModel):
    videoId: Optional[str] = None
    videoUrl: Optional[str] = None


def _relevance_daily_log_path() -> str:
    """
    Compute daily JSONL path for video relevance test logs.
    Pattern: logs/relevance_test/YYYY-MM-DD.jsonl
    Override base dir with RELEVANCE_TEST_LOG_DIR if provided.
    """
    day = date.today().isoformat()
    base_dir = (os.getenv("RELEVANCE_TEST_LOG_DIR") or "logs/relevance_test").strip() or "logs/relevance_test"
    try:
        os.makedirs(base_dir, exist_ok=True)
    except Exception:
        pass
    return os.path.join(base_dir, f"{day}.jsonl")


def _maybe_upload_previous_relevance_test_log_to_s3() -> None:
    """
    If AWS_S3_BUCKET is set, upload yesterday's relevance_test daily JSONL to S3.
    Env:
      - AWS_S3_BUCKET (required to enable)
      - AWS_REGION / AWS_DEFAULT_REGION (optional)
      - S3_RELEVANCE_TEST_LOGS_PREFIX (default: logs/relevance_test)
      - S3_SET_PUBLIC_READ (truthy to set ACL=public-read)
      - DELETE_LOCAL_RELEVANCE_TEST_LOGS (truthy to remove yesterday's local file after successful upload)
    Soft-fail on all errors.
    """
    bucket = os.getenv("AWS_S3_BUCKET")
    if not bucket:
        return
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    prefix = (os.getenv("S3_RELEVANCE_TEST_LOGS_PREFIX", "logs/relevance_test") or "logs/relevance_test").strip("/")
    local_dir = os.getenv("RELEVANCE_TEST_LOG_DIR", "logs/relevance_test")
    yday = (date.today() - timedelta(days=1)).isoformat()
    local_path = os.path.join(local_dir, f"{yday}.jsonl")
    if not os.path.isfile(local_path):
        return
    s3_key = f"{prefix}/{yday}.jsonl"
    try:
        import boto3  # type: ignore
        s3 = boto3.client("s3", region_name=region) if region else boto3.client("s3")
        extra: Dict[str, Any] = {"ContentType": "application/json"}
        if (os.getenv("S3_SET_PUBLIC_READ", "false").strip().lower() in {"1", "true", "yes", "on"}):
            extra["ACL"] = "public-read"
        with open(local_path, "rb") as fh:
            s3.put_object(Bucket=bucket, Key=s3_key, Body=fh, **extra)
        if (os.getenv("DELETE_LOCAL_RELEVANCE_TEST_LOGS", "false").strip().lower() in {"1", "true", "yes", "on"}):
            try:
                os.remove(local_path)
            except Exception:
                pass
    except Exception:
        try:
            LOGGER.debug("S3 upload for relevance_test daily log failed", exc_info=True)
        except Exception:
            pass


def _log_jsonl_line(data: Dict[str, Any]) -> None:
    global _REL_S3_ATTEMPTED
    if not _REL_S3_ATTEMPTED:
        try:
            _maybe_upload_previous_relevance_test_log_to_s3()
        except Exception:
            pass
        _REL_S3_ATTEMPTED = True
    path = _relevance_daily_log_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except Exception:
        path = os.path.basename(path)
    try:
        envelope = {
            "ts": datetime.now(timezone.utc).isoformat(),
            **data,
        }
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(envelope, ensure_ascii=False) + "\n")
    except Exception as e:
        # Do not fail the API due to logging errors, but surface error to server logs
        try:
            LOGGER.error("relevance_test.log_write_failed path=%s error=%s", str(path), str(e))
        except Exception:
            pass


_YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def _extract_video_id(token: Optional[str]) -> Optional[str]:
    """
    Extract a YouTube videoId (11 chars) from a raw id or a url.
    """
    if not token:
        return None
    s = token.strip()
    if not s:
        return None
    # Already a bare ID
    if _YT_ID_RE.fullmatch(s):
        return s
    # Try parse as URL
    try:
        u = urlparse(s)
        host = (u.netloc or "").lower()
        if "youtu.be" in host:
            cand = u.path.lstrip("/").split("/")[0]
            return cand if _YT_ID_RE.fullmatch(cand or "") else None
        if "youtube.com" in host:
            qs = parse_qs(u.query or "")
            v = (qs.get("v") or [None])[0]
            if v and _YT_ID_RE.fullmatch(v):
                return v
            # Shorts: /shorts/{id}
            parts = [p for p in (u.path or "").split("/") if p]
            if len(parts) >= 2 and parts[0] in {"shorts", "embed", "live"}:
                cand = parts[1]
                return cand if _YT_ID_RE.fullmatch(cand or "") else None
    except Exception:
        return None
    return None


def _parse_duration_seconds(meta: Dict[str, Any]) -> Optional[int]:
    """
    Attempt to derive duration in seconds from common RapidAPI fields.
    """
    candidates = [
        meta.get("lengthSeconds"),
        meta.get("length_seconds"),
        meta.get("duration"),
        meta.get("durationSec"),
        meta.get("duration_seconds"),
    ]
    for c in candidates:
        if c is None:
            continue
        # numeric-like
        try:
            s = str(c).strip()
            if s.isdigit():
                val = int(s)
                return val if val >= 0 else None
            # HH:MM:SS or MM:SS
            if ":" in s:
                parts = s.split(":")
                parts = [int(p) for p in parts]
                if len(parts) == 3:
                    h, m, sec = parts
                elif len(parts) == 2:
                    h, m, sec = 0, parts[0], parts[1]
                else:
                    continue
                total = int(h) * 3600 + int(m) * 60 + int(sec)
                return total if total >= 0 else None
        except Exception:
            continue
    return None


def _to_int(val: Any) -> Optional[int]:
    try:
        if val is None:
            return None
        s = str(val).replace(",", "").strip()
        if not s:
            return None
        return int(float(s))
    except Exception:
        return None


async def _fetch_rapid_metadata_test(video_id: str) -> Dict[str, Any]:
    """
    Call RapidAPI using the TEST key only (no fallback to production keys).
    Endpoint: https://yt-api.p.rapidapi.com/dl?id={video_id}
    """
    api_key = get_secret("RAPIDAPI_TEST_KEY") or get_secret("RAPID_API_KEY") or get_secret("RAPIDAPI_KEY")
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "RAPID_API_KEY is not configured in settings"},
        )
    url = "https://yt-api.p.rapidapi.com/dl"
    host = "yt-api.p.rapidapi.com"
    params = {"id": video_id}
    cgeo = os.getenv("RAPID_CGEO")
    if cgeo:
        params["cgeo"] = cgeo

    headers = {
        "X-RapidAPI-Key": api_key,
        "X-RapidAPI-Host": host,
        "Content-Type": "application/json",
    }

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, headers=headers, params=params, timeout=30.0)
        if resp.status_code != 200:
            LOGGER.error("RapidAPI TEST call failed: %s - %s", resp.status_code, resp.text)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={"error": "RapidAPI error", "statusCode": resp.status_code, "body": resp.text[:500]},
            )
        data = resp.json()
        return data if isinstance(data, dict) else {}
    except HTTPException:
        raise
    except Exception as e:
        LOGGER.exception("RapidAPI TEST call raised exception: %s", e)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"error": f"RapidAPI request failed: {str(e)}"},
        )


def _build_llm_item_from_metadata(video_id: str, meta: Dict[str, Any]) -> Dict[str, Any]:
    """
    Map RapidAPI metadata (dl endpoint) to the home_selection prompt schema.
    Only fields available are populated; others remain None or sensible defaults.
    """
    # Flexible title/description extraction
    title = meta.get("title") or (meta.get("videoDetails") or {}).get("title") or (meta.get("video") or {}).get("title")
    description = meta.get("description") or (meta.get("videoDetails") or {}).get("shortDescription") or ""
    language = (meta.get("language") or meta.get("lang") or "").strip().lower() or None
    channel_id = meta.get("channelId") or (meta.get("channel") or {}).get("id") or (meta.get("videoDetails") or {}).get("channelId")
    view_count = _to_int(meta.get("viewCount") or (meta.get("videoDetails") or {}).get("viewCount"))
    duration_sec = _parse_duration_seconds(meta)

    # Shorts heuristic
    is_short = False
    try:
        flag = meta.get("isShort")
        is_short = bool(flag) if flag is not None else False
    except Exception:
        is_short = False
    badges = ["Shorts"] if (is_short or (duration_sec is not None and duration_sec <= 90)) else []

    return {
        "videoId": video_id,
        "title": title,
        "description": description or "",
        "language": language,
        "durationSec": duration_sec,
        "channelId": channel_id,
        "rankPosition": None,
        "heuristicSelected": False,
        "heuristicSkipReason": None,
        "aiRelevanceScore": None,
        "trendProbability": None,
        "channelFollowStatus": None,
        "viewCount": view_count,
        "badges": badges,
        "watchUrl": f"https://www.youtube.com/watch?v={video_id}",
        "notes": None,
    }


@router.post("/test")
async def test_video_relevance(
    payload: RelevanceTestRequest = Body(...),
    auth: None = Depends(require_auth),
) -> Dict[str, Any]:
    """
    Test AI relevance for a single YouTube video by URL or ID.
    - Extracts videoId from URL if needed
    - Fetches metadata via RapidAPI using RAPIDAPI_TEST_KEY
    - Calls the LLM with prompts/home_selection_prompt.txt
    - Logs LLM input/output to logs/video_relevance_test.log (JSONL)
    - Returns {"decisions": [...]}
    """
    # 1) Resolve videoId
    raw_id = (payload.videoId or "").strip() if payload.videoId else None
    raw_url = (payload.videoUrl or "").strip() if payload.videoUrl else None
    video_id = _extract_video_id(raw_id) if raw_id else None
    if not video_id:
        video_id = _extract_video_id(raw_url)
    if not video_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={"error": "Provide a valid videoId or videoUrl"})

    # 2) Fetch RapidAPI metadata (TEST key only)
    metadata = await _fetch_rapid_metadata_test(video_id)

    # 3) Build LLM input
    llm_item = _build_llm_item_from_metadata(video_id, metadata)
    llm_input: List[Dict[str, Any]] = [llm_item]

    # 4) Load prompt and call LLM (use test prompt specific to this API)
    system_prompt = _load_test_prompt()
    # Log only the videos payload (no prompt)
    _log_jsonl_line({"section": "relevance_test", "direction": "input", "user": llm_input})

    try:
        decisions = home_call_llm(system_prompt, llm_input)
    except Exception as e:
        _log_jsonl_line({"section": "relevance_test", "direction": "error", "error": str(e)})
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail={"error": f"LLM call failed: {str(e)}"})

    # 5) Log output (JSONL)
    _log_jsonl_line({"section": "relevance_test", "direction": "output", "decisions": decisions})
 
    # 6) Return response including LLM input/output, RapidAPI metadata, and video details (no prompt)
    return {
        "videoId": video_id,
        "videoDetails": llm_item,
        "rapidApi": metadata,
        "llmInput": llm_input,
        "llmOutput": {"decisions": decisions},
        "decisions": decisions
    }
