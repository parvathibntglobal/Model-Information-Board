from __future__ import annotations

import json  # PORT FIX (2026-12-14): the JSON log writer below used json, never imported (ruff F821); its NameError was swallowed, so nothing was written
import os
import re
import logging
from pathlib import Path
from typing import Optional, List, Tuple, Any, Dict
from datetime import date, timedelta, datetime, timezone

from dotenv import load_dotenv

try:
    import psycopg  # type: ignore
    from psycopg.rows import dict_row  # type: ignore
except Exception:  # pragma: no cover
    psycopg = None  # type: ignore
    dict_row = None  # type: ignore

# Reuse the existing SRT utils (parsing + dataclass) from the transcriber package
try:
    from src.pipeline.youtube_transcriber.src.srt_correction.srt_utils import parse_srt, SrtSegment  # noqa: E402
except Exception:  # pragma: no cover
    # Minimal fallback dataclass if import path changes; parser still required upstream
    from dataclasses import dataclass  # type: ignore

    @dataclass
    class SrtSegment:  # type: ignore
        index: int
        start: float
        end: float
        text: str
        speaker: Optional[str] = None

    # Minimal fallback SRT parser to avoid hard dependency on transcriber package
    def _srt_time_to_seconds(ts: str) -> float:
        ts = ts.strip()
        h, m, rest = ts.split(":")
        s, ms = rest.split(",")
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0

    def parse_srt(path: str, infer_speaker_prefix: bool = True) -> List[SrtSegment]:  # type: ignore
        segments: List[SrtSegment] = []
        if not os.path.exists(path) or not os.path.isfile(path):
            return segments

        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()

        content = content.replace("\r\n", "\n").replace("\r", "\n")
        blocks = re.split(r"\n\s*\n", content.strip(), flags=re.MULTILINE)

        idx_counter = 1
        time_re = re.compile(r"^\s*(\d{2}:\d{2}:\d{2},\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2},\d{3})\s*$")
        for block in blocks:
            lines = [ln for ln in block.split("\n") if ln.strip() != ""]
            if not lines:
                continue

            time_line_ix = 0
            if re.match(r"^\d+\s*$", lines[0].strip()):
                time_line_ix = 1
            if time_line_ix >= len(lines):
                continue

            m = time_re.match(lines[time_line_ix].strip())
            if not m:
                # try next two lines for a time line
                found = None
                max_k = min(3, len(lines))
                for k in range(max_k):
                    mm = time_re.match(lines[k].strip())
                    if mm:
                        found = (mm, k)
                        break
                if not found:
                    continue
                m, time_line_ix = found

            try:
                start = _srt_time_to_seconds(m.group(1))
                end = _srt_time_to_seconds(m.group(2))
            except Exception:
                continue

            text_lines = lines[time_line_ix + 1 :] if (time_line_ix + 1) < len(lines) else []
            text = "\n".join(text_lines).strip()

            speaker = None
            if infer_speaker_prefix and text:
                sp = re.match(r"^\s*([Ss][Pp][Ee][Aa][Kk][Ee][Rr][\s\-_]*\d{0,2})\s*:\s*(.+)$", text)
                if sp:
                    speaker = sp.group(1).strip()
                    text = sp.group(2).strip()

            segments.append(SrtSegment(index=idx_counter, start=start, end=end, text=text, speaker=speaker))
            idx_counter += 1

        return segments


class TranscriptProcessor:
    """
    Processes downloaded subtitle (.srt) files:
    - Cleans text (remove timestamps, fillers, whitespace/punct normalization)
    - Stores per-video subtitle and merged_text in video_texts table
    - Writes an aggregated cleaned .txt per video into cleaned_dir

    DB:
      - Uses POSTGRES_URL from environment for psycopg connection
      - Requires video_texts table (yt_video_id PK) and transcripts table for transcriptions

    Files:
      - subtitle_dir: directory containing *.srt (canonical: <video_id>.srt or <video_id>_captions.srt)
      - cleaned_dir: output directory for aggregated cleaned text files
    """

    def __init__(self, subtitle_dir: str, cleaned_dir: str):
        self.subtitle_dir = Path(subtitle_dir)
        self.cleaned_dir = Path(cleaned_dir)
        self.cleaned_dir.mkdir(exist_ok=True, parents=True)
        load_dotenv()

        # Unified subtitle logger (daily plaintext rotation under SUBTITLE_LOG_DIR)
        self.logger = _subtitle_logger()

    # ---------------- STEP 2: Clean ----------------
    def clean_text(self, text: str) -> str:
        # Remove timestamps if present
        text = re.sub(r"\d{1,2}:\d{2}(:\d{2})?", "", text)
        # Remove filler words
        fillers = ["uh", "um", "ah", "er", "like", "you know"]
        for filler in fillers:
            text = re.sub(rf"\b{re.escape(filler)}\b", "", text, flags=re.IGNORECASE)
        # Normalize whitespace
        text = re.sub(r"\s+", " ", text).strip()
        # Normalize punctuation spacing
        text = re.sub(r'\s([?.!,"\'](?:\s|$))', r"\1", text)
        return text

    # ---------------- Merge transcript+subtitle ----------------
    def merge_transcript_and_srt(self, transcript: str, srt: str) -> str:
        """
        Clean and merge transcript and SRT texts, deduplicating repeated sentences.
        Priority: keep transcript sentences first in original order, then append unique SRT sentences.
        Ensures the result ends with a period.
        """
        t = self.clean_text(transcript or "")
        s = self.clean_text(srt or "")

        # Split into simple sentence-like chunks by ". " preserving order
        t_parts = [p.strip() for p in t.split(". ") if p.strip()]
        s_parts = [p.strip() for p in s.split(". ") if p.strip()]

        # Deduplicate with preference to transcript ordering/content
        seen = set()
        merged_parts: list[str] = []

        for p in t_parts:
            key = p.lower()
            if key not in seen:
                merged_parts.append(p)
                seen.add(key)

        for p in s_parts:
            key = p.lower()
            if key not in seen:
                merged_parts.append(p)
                seen.add(key)

        merged = ". ".join(merged_parts).strip()
        if merged and not merged.endswith("."):
            merged += "."
        return merged

    def merge_db_for_video(self, yt_video_id: str) -> dict:
        """
        Merge per-segment transcripts.transcription with SRT (from filesystem),
        aggregate into a single merged_text and store in video_texts.merged_text.
        Also upserts video_texts.subtitle if SRT is available.
        """
        if not (yt_video_id or "").strip():
            return {"video_id": yt_video_id, "ok": False, "reason": "invalid video id"}

        conn = self._connect()
        segments_total = 0
        merged_text = ""
        try:
            # Build SRT map: segment_index -> cleaned text, and aggregate subtitle text
            srt_path = self._find_srt_path(yt_video_id)
            srt_map: dict[int, str] = {}
            srt_lines: List[str] = []
            if srt_path and srt_path.exists():
                srt_segments = parse_srt(str(srt_path), infer_speaker_prefix=False)
                for seg in srt_segments:
                    cleaned = self.clean_text(seg.text or "")
                    srt_map[seg.index - 1] = cleaned  # zero-based index
                    if cleaned:
                        srt_lines.append(cleaned)

            merged_segments: List[str] = []
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    "SELECT segment_id, transcription FROM transcripts WHERE yt_video_id = %s ORDER BY segment_id",
                    (yt_video_id,),
                )
                rows = cur.fetchall() or []
                segments_total = len(rows)
                for r in rows:
                    seg_id = int(r["segment_id"])
                    tr_txt = (r["transcription"] or "").strip()
                    srt_txt = srt_map.get(seg_id, "")
                    merged = self.merge_transcript_and_srt(tr_txt, srt_txt)
                    if merged:
                        merged_segments.append(merged)

            merged_text = " ".join(merged_segments).strip()
            subtitle_text = " ".join(srt_lines).strip() if srt_lines else None

            # Upsert into video_texts
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO video_texts (yt_video_id, merged_text, subtitle, created_at, updated_at)
                    VALUES (%s, %s, %s, NOW(), NOW())
                    ON CONFLICT (yt_video_id) DO UPDATE SET
                        merged_text = COALESCE(EXCLUDED.merged_text, video_texts.merged_text),
                        subtitle = COALESCE(EXCLUDED.subtitle, video_texts.subtitle),
                        updated_at = NOW()
                    """,
                    (yt_video_id, merged_text if merged_text else None, subtitle_text),
                )
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            try:
                self._put_connect(conn)
            except Exception:
                pass

        return {"video_id": yt_video_id, "ok": True, "segments": segments_total, "merged_chars": len(merged_text)}

    def _upsert_video_texts(
        self,
        conn: Any,
        yt_video_id: str,
        *,
        subtitle: Optional[str] = None,
        merged_text: Optional[str] = None,
        summary: Optional[str] = None,
        categories_csv: Optional[str] = None,
    ) -> None:
        """
        Upsert into video_texts for the given video id. Only provided fields are updated.
        """
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO video_texts (yt_video_id, subtitle, merged_text, summary, categories_csv, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, NOW(), NOW())
                ON CONFLICT (yt_video_id) DO UPDATE SET
                    subtitle = COALESCE(EXCLUDED.subtitle, video_texts.subtitle),
                    merged_text = COALESCE(EXCLUDED.merged_text, video_texts.merged_text),
                    summary = COALESCE(EXCLUDED.summary, video_texts.summary),
                    categories_csv = COALESCE(EXCLUDED.categories_csv, video_texts.categories_csv),
                    updated_at = NOW()
                """,
                (yt_video_id, subtitle, merged_text, summary, categories_csv),
            )

    # ---------------- Internals ----------------

    def _connect(self):
        from src.db_pool import _get_bg_pool
        return _get_bg_pool().getconn()

    def _put_connect(self, conn):
        from src.db_pool import _get_bg_pool
        _get_bg_pool().putconn(conn)

    def _ensure_video_row(self, conn: Any, yt_video_id: str) -> None:
        """
        Ensure FK prerequisites exist before writing to transcripts:
        - A placeholder channel (channels.yt_channel_id = 'unknown_{video_id}') exists
        - A minimal videos row exists referencing that channel
        This avoids FK failures when running the subtitle importer standalone.
        """
        placeholder_channel = f"unknown_{yt_video_id}"
        watch_url = f"https://www.youtube.com/watch?v={yt_video_id}"
        with conn.cursor() as cur:
            # If video already exists, nothing to do
            cur.execute("SELECT 1 FROM videos WHERE yt_video_id = %s LIMIT 1", (yt_video_id,))
            if cur.fetchone():
                return
            # Ensure channel exists
            cur.execute("SELECT 1 FROM channels WHERE yt_channel_id = %s LIMIT 1", (placeholder_channel,))
            if not cur.fetchone():
                cur.execute(
                    """
                    INSERT INTO channels (yt_channel_id, updated_at)
                    VALUES (%s, NOW())
                    ON CONFLICT (yt_channel_id) DO NOTHING
                    """,
                    (placeholder_channel,),
                )
            # Insert minimal video row
            cur.execute(
                """
                INSERT INTO videos (yt_video_id, yt_channel_id, title, watch_url, updated_at)
                VALUES (%s, %s, %s, %s, NOW())
                ON CONFLICT (yt_video_id) DO NOTHING
                """,
                (yt_video_id, placeholder_channel, yt_video_id, watch_url),
            )

    def _find_srt_path(self, video_id: str) -> Optional[Path]:
        """
        Resolve a likely SRT path for the given video id.
        Preference:
          1) <video_id>.srt
          2) <video_id>_captions.srt
          3) First glob match of <video_id>*.srt
        """
        candidates = [
            self.subtitle_dir / f"{video_id}.srt",
            self.subtitle_dir / f"{video_id}_captions.srt",
        ]
        for p in candidates:
            if p.exists():
                return p
        # Fallback glob
        matches = sorted(self.subtitle_dir.glob(f"{video_id}*.srt"))
        return matches[0] if matches else None


    def process_video(self, video_id: str) -> dict:
        """
        Process a single video's SRT:
        - parse
        - clean per segment
        - upsert to video_texts.subtitle
        - write cleaned aggregate file cleaned_dir/<video_id>.txt

        Returns a dict summary with counts and file paths.
        """
        srt_path = self._find_srt_path(video_id)
        try:
            _subtitle_jsonl_log({"event": "subtitle.processor.start", "video_id": video_id, "srt_exists": bool(srt_path and srt_path.exists())})
        except Exception:
            pass
        if not srt_path or not srt_path.exists():
            self.logger.info("SRT not found for video_id=%s dir=%s", video_id, str(self.subtitle_dir))
            try:
                _subtitle_jsonl_log({"event": "subtitle.processor.missing", "video_id": video_id, "dir": str(self.subtitle_dir)})
            except Exception:
                pass
            return {"video_id": video_id, "ok": False, "reason": "SRT not found"}

        segments = parse_srt(str(srt_path), infer_speaker_prefix=False)
        if not segments:
            self.logger.info("No segments parsed from SRT for video_id=%s file=%s", video_id, str(srt_path))
            try:
                _subtitle_jsonl_log({"event": "subtitle.processor.no_segments", "video_id": video_id, "srt": str(srt_path)})
            except Exception:
                pass
            return {"video_id": video_id, "ok": False, "reason": "No segments in SRT", "srt": str(srt_path)}

        # Clean and aggregate
        cleaned_lines: List[str] = []
        for seg in segments:
            cleaned = self.clean_text(seg.text or "")
            if cleaned:
                cleaned_lines.append(cleaned)

        full_subtitle_text = " ".join(cleaned_lines).strip()

        # Persist to DB (video_texts.subtitle)
        conn = self._connect()
        try:
            # Ensure FK prerequisites (channels/videos) exist to avoid FK violations
            try:
                self._ensure_video_row(conn, video_id)
            except Exception as e:
                # Non-fatal: ensure connection not left in aborted state
                try:
                    self.logger.info("ensure_video_row failed video_id=%s error=%s", video_id, str(e))
                except Exception:
                    pass
                try:
                    conn.rollback()
                except Exception:
                    pass

            self._upsert_video_texts(conn, video_id, subtitle=full_subtitle_text if full_subtitle_text else None)
            conn.commit()
            self.logger.info("Saved cleaned SRT to video_texts video_id=%s segments_in_file=%d", video_id, len(segments))
            try:
                _subtitle_jsonl_log({
                    "event": "subtitle.processor.saved",
                    "video_id": video_id,
                    "segments": len(segments),
                    "chars": len(full_subtitle_text or ""),
                })
            except Exception:
                pass
        except Exception as e:
            try:
                self.logger.info("Failed to save cleaned SRT into video_texts video_id=%s error=%s", video_id, str(e))
            except Exception:
                pass
            try:
                conn.rollback()
            except Exception:
                pass
            try:
                _subtitle_jsonl_log({"event": "subtitle.processor.error", "video_id": video_id, "error": str(e)})
            except Exception:
                pass
            raise
        finally:
            try:
                self._put_connect(conn)
            except Exception:
                pass

        # Aggregate cleaned text to a simple .txt
        out_txt = self.cleaned_dir / f"{video_id}.txt"
        # Disabled file write to cleaned_subtitles by request. Uncomment to re-enable.
        # try:
        #     # Write the whole aggregated cleaned text (single concatenated block), not per-line segments
        #     full_text_for_file = full_subtitle_text
        #     out_txt.write_text((full_text_for_file + "\n") if full_text_for_file else "\n", encoding="utf-8")
        # except Exception as e:
        #     # Do not fail pipeline for file write issues
        #     try:
        #         self.logger.info("Failed writing cleaned aggregate txt video_id=%s path=%s error=%s", video_id, str(out_txt), str(e))
        #     except Exception:
        #         pass

        return {
            "video_id": video_id,
            "ok": True,
            "segments": len(segments),
            "srt": str(srt_path),
            "cleaned_txt": str(out_txt),
        }


# ------------------------------
# Shared subtitle logging helpers (daily JSONL + S3)
# ------------------------------
_SUB_S3_ATTEMPTED = False  # ensure S3 upload of yesterday's subtitle daily JSONL is attempted once per process


def _subtitle_day() -> str:
    return date.today().isoformat()


def _subtitle_base_dir() -> str:
    # Env override; default logs/subtitle
    base = (os.getenv("SUBTITLE_LOG_DIR") or os.path.join("logs", "subtitle")).strip()
    return base or os.path.join("logs", "subtitle")


def _subtitle_daily_jsonl_path() -> str:
    base_dir = _subtitle_base_dir()
    try:
        os.makedirs(base_dir, exist_ok=True)
    except Exception:
        pass
    return os.path.join(base_dir, f"{_subtitle_day()}.jsonl")


def _subtitle_daily_plaintext_path() -> str:
    base_dir = _subtitle_base_dir()
    try:
        os.makedirs(base_dir, exist_ok=True)
    except Exception:
        pass
    return os.path.join(base_dir, f"{_subtitle_day()}.log")


def _maybe_upload_previous_subtitle_log_to_s3() -> None:
    """
    If AWS_S3_BUCKET is set, upload yesterday's subtitle daily JSONL to S3.
    Env:
      - AWS_S3_BUCKET (required to enable)
      - AWS_REGION / AWS_DEFAULT_REGION (optional)
      - S3_SUBTITLE_LOGS_PREFIX (default: logs/subtitle)
      - S3_SET_PUBLIC_READ (truthy to set ACL=public-read)
      - DELETE_LOCAL_SUBTITLE_LOGS (truthy to remove yesterday's local file after successful upload)
    Soft-fail on all errors.
    """
    bucket = os.getenv("AWS_S3_BUCKET")
    if not bucket:
        return
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    prefix = (os.getenv("S3_SUBTITLE_LOGS_PREFIX", "logs/subtitle") or "logs/subtitle").strip("/")
    local_dir = _subtitle_base_dir()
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
        if (os.getenv("DELETE_LOCAL_SUBTITLE_LOGS", "false").strip().lower() in {"1", "true", "yes", "on"}):
            try:
                os.remove(local_path)
            except Exception:
                pass
    except Exception:
        try:
            logging.getLogger("subtitle").debug("S3 upload for subtitle daily log failed", exc_info=True)
        except Exception:
            pass


def _subtitle_jsonl_log(obj: Dict[str, Any]) -> None:
    global _SUB_S3_ATTEMPTED
    if not _SUB_S3_ATTEMPTED:
        try:
            _maybe_upload_previous_subtitle_log_to_s3()
        except Exception:
            pass
        _SUB_S3_ATTEMPTED = True
    path = _subtitle_daily_jsonl_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except Exception:
        path = os.path.basename(path)
    try:
        rec = obj if isinstance(obj, dict) else {"data": obj}
        if "ts" not in rec:
            rec = {"ts": datetime.now(timezone.utc).isoformat(), **rec}
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _subtitle_logger() -> logging.Logger:
    logger = logging.getLogger("subtitle")
    if not logger.handlers:
        try:
            daily_path = _subtitle_daily_plaintext_path()
            os.makedirs(os.path.dirname(daily_path), exist_ok=True)
            fh = logging.FileHandler(daily_path)
            fh.setLevel(logging.INFO)
            fh.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
            logger.addHandler(fh)
        except Exception:
            pass
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger

    def process_many(self, video_ids: List[str]) -> List[dict]:
        return [self.process_video(vid) for vid in video_ids if (vid or "").strip()]
