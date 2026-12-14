"""
S3 fallback for the local SRT cache.

Background: ``src/jobs/srt_backup_cron.py`` uploads yesterday's SRT files from
``downloads/`` to S3 under ``{S3_SRT_BACKUP_PREFIX}/{rel_path}`` and deletes
the local copy after upload+verify. So when something later asks for the SRT
of a video collected more than a day ago, the local file may be gone.

This helper checks S3 first and rehydrates the file to local disk so all
downstream consumers (``parse_srt``, ``_read_srt_text``, the article
generators) keep using local paths unchanged.

The function is a no-op (returns None) when:
- ``SRT_S3_FALLBACK_ENABLED`` is false
- ``AWS_S3_BUCKET`` is unset
- ``boto3`` isn't installed
- the key is missing in S3
- any AWS credentials / network error happens

Callers must always be ready for None and proceed with their next fallback
(yt-dlp / RapidAPI).
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

try:
    from src.settings_provider import get_setting_value  # type: ignore
except Exception:
    get_setting_value = lambda key, default=None: os.getenv(key, default)  # type: ignore


_logger = logging.getLogger("yt.srt_storage")


def _enabled() -> bool:
    raw = get_setting_value("SRT_S3_FALLBACK_ENABLED", None)
    if raw is None:
        raw = os.getenv("SRT_S3_FALLBACK_ENABLED")
    if raw is None:
        return True
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _min_bytes() -> int:
    raw = get_setting_value("SRT_MIN_BYTES", None)
    if raw is None:
        raw = os.getenv("SRT_MIN_BYTES")
    try:
        return int(str(raw).strip()) if raw is not None and str(raw).strip() != "" else 200
    except Exception:
        return 200


def fetch_srt_from_s3(video_id: str, out_dir: Path) -> Optional[str]:
    """
    If ``downloads/{video_id}.srt`` was uploaded to S3 by the backup cron,
    download it back to ``out_dir/{video_id}.srt`` and return that local path.
    Returns None when the object isn't there or any precondition fails.
    """
    if not _enabled():
        return None

    bucket = (os.getenv("AWS_S3_BUCKET") or "").strip()
    if not bucket:
        return None

    try:
        import boto3  # type: ignore
        from botocore.exceptions import ClientError  # type: ignore
    except Exception:
        # boto3 not installed in this environment — silent no-op.
        return None

    out_dir.mkdir(parents=True, exist_ok=True)
    local_path = out_dir / f"{video_id}.srt"

    region = (os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "").strip() or None
    s3_prefix = (os.getenv("S3_SRT_BACKUP_PREFIX", "downloads") or "downloads").strip("/")
    key = f"{s3_prefix}/{video_id}.srt"

    try:
        s3 = boto3.client("s3", region_name=region) if region else boto3.client("s3")
        s3.download_file(bucket, key, str(local_path))
    except ClientError as exc:
        # 404 / 403 / NoSuchKey — typical "we don't have it" responses.
        code = ""
        try:
            code = (exc.response or {}).get("Error", {}).get("Code", "")
        except Exception:
            pass
        if code in {"404", "NoSuchKey", "NotFound"}:
            return None
        _logger.debug("srt_storage: S3 lookup failed for %s (key=%s, code=%s)", video_id, key, code)
        return None
    except Exception as exc:
        _logger.debug("srt_storage: unexpected S3 error for %s: %r", video_id, exc)
        return None

    # Sanity: if S3 returned something, make sure it isn't a tiny stub.
    try:
        if not local_path.is_file() or local_path.stat().st_size < _min_bytes():
            try:
                local_path.unlink()
            except Exception:
                pass
            return None
    except Exception:
        return None

    _logger.info("srt_storage: rehydrated %s from S3 (key=%s, size=%d)", video_id, key, local_path.stat().st_size)
    return str(local_path)


__all__ = ["fetch_srt_from_s3"]
