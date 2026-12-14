from __future__ import annotations

import json
import logging
import os
import time as _time
from datetime import datetime, timezone, date, timedelta
from typing import Any, Dict, List, Optional

try:
    import tiktoken
except ImportError:
    tiktoken = None

try:
    import psycopg
    from psycopg.rows import dict_row
except Exception:
    psycopg = None

from src.db_pool import get_bg_connection
from src.pipeline.youtube_transcriber.src.agentic.llm.openrouter_client import OpenRouterClient

try:
    from src.settings_provider import get_setting_value
except ImportError:
    get_setting_value = lambda *a, **kw: None

try:
    from src.llm_usage_tracker import track_llm_usage, extract_usage
except Exception:
    track_llm_usage = lambda **kwargs: None
    extract_usage = lambda resp_json: {}

logger = logging.getLogger("yt.topic_generation_agent")

_TG_S3_ATTEMPTED = False  # guard to try S3 upload of yesterday's file once per process


def setup_topic_generation_logger() -> logging.Logger:
    """
    Configure and return the dedicated 'topic_generation' logger writing to
    logs/topic_generation/{YYYY-MM-DD}.log.  Safe to call multiple times.
    """
    from src.pipeline_logger import DailyFolderHandler

    logger = logging.getLogger("topic_generation")
    logger.setLevel(logging.INFO)

    if not any(isinstance(h, DailyFolderHandler) for h in logger.handlers):
        fh = DailyFolderHandler("topic_generation")
        fh.setLevel(logging.INFO)
        fh.setFormatter(logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s"))
        logger.addHandler(fh)

    logger.propagate = False
    return logger


def count_tokens(text: str, model: str = "gpt-3.5-turbo") -> int:
    """
    Count tokens in text using tiktoken for the specified model.
    Falls back to len(text.split()) * 1.3 if tiktoken unavailable.
    """
    if not text.strip():
        return 0
    if tiktoken is None:
        # Rough estimate: words * 1.3
        return int(len(text.split()) * 1.3)
    try:
        encoding = tiktoken.encoding_for_model(model)
        return len(encoding.encode(text))
    except Exception:
        return int(len(text.split()) * 1.3)


class TopicGenerationAgent:
    """
    Topic Generation Agent: Divides transcription into token-limited sections and generates unique topics iteratively.
    Runs after transcription, before clustering. Outputs a flat list of unique topic strings.
    Logs exact input/output to logs/topic_generation.log.
    """

    def __init__(
        self,
        logger: Optional[logging.Logger] = None,
        prompt_path: Optional[str] = None,
    ) -> None:
        self.logger = logger or setup_topic_generation_logger()
        self.prompt_path = (
            prompt_path
            or os.getenv("TOPIC_GENERATION_PROMPT_PATH", "prompts/Topic_Generation_Agent_Prompt.md")
        )
        self.min_tokens = int(os.getenv("TOPIC_SECTION_MIN_TOKENS", "2500"))
        self.max_tokens = int(os.getenv("TOPIC_SECTION_MAX_TOKENS", "3000"))
        self.model = get_setting_value("OPENROUTER_MODEL") or os.getenv("OPENROUTER_MODEL", "google/gemini-2.5-flash")

    async def run(
        self,
        video_id: str,
        segments: List[Dict[str, Any]],
    ) -> List[str]:
        """
        Run topic generation on the provided segments for the video.
        Divides into sections, generates topics iteratively avoiding duplicates.
        Returns the accumulated list of unique topics.
        """
        if not segments:
            self.logger.warning(f"No segments provided for topic generation video_id={video_id}")
            return []

        # Prepare transcription details (similar to clustering)
        trans_details: List[Dict[str, Any]] = []
        for seg in segments:
            trans_details.append(
                {
                    "start_time": seg.get("start_time", ""),
                    "end_time": seg.get("end_time", ""),
                    "speaker": seg.get("speaker", ""),
                    "transcription": seg.get("transcription", "").strip(),
                    "segment_id": seg.get("segment_id", 0),
                    "yt_video_id": video_id,
                }
            )

        # Section the transcription
        sections = self._section_transcription(trans_details)
        if not sections:
            self.logger.warning(f"No sections created for video_id={video_id}")
            return []

        total_tokens = count_tokens(" ".join(s["text"] for s in sections), self.model)
        self.logger.info(f"Sectioned {len(trans_details)} segments into {len(sections)} sections (total_tokens={total_tokens}) for video_id={video_id}")

        # Iteratively generate topics
        all_topics: List[str] = []
        system_prompt = self._load_system_prompt()

        client = OpenRouterClient()

        for idx, section in enumerate(sections, 1):
            section_text = section["text"]
            section_tokens = count_tokens(section_text, self.model)
            previous_topics = all_topics if idx > 1 else []

            user_payload: Dict[str, Any] = {
                "transcription_section": section["segments"],
                "total_transcription_tokens": total_tokens,
                "current_section_tokens": section_tokens,
                "section_index": idx,
                "previous_topics": previous_topics,
            }

            self._log_io(
                {
                    "type": "input",
                    "system": system_prompt,
                    "user": user_payload,
                    "section_index": idx,
                },
                video_id=video_id,
            )

            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
            ]

            t0 = _time.time()
            try:
                resp_json, raw_text = await client.complete_json(
                    messages, temperature=0.1, strict=True, caller="topic_generation_agent"
                )
                latency_ms = int((_time.time() - t0) * 1000)
                new_topics: List[str] = (
                    resp_json if isinstance(resp_json, list) else []
                )
                # Filter and add unique topics
                for topic in new_topics:
                    if isinstance(topic, str) and topic.strip() and topic not in all_topics:
                        all_topics.append(topic.strip())

                track_llm_usage(
                    module="topic_generation_agent",
                    step_label=f"generate_topics_section_{idx}",
                    model=self.model,
                    latency_ms=latency_ms,
                    http_status=200,
                )

                self._log_io(
                    {
                        "type": "output",
                        "json": new_topics,
                        "raw": raw_text or "",
                        "accumulated_topics_count": len(all_topics),
                        "section_index": idx,
                    },
                    video_id=video_id,
                )
                self.logger.info(
                    f"Section {idx} generated {len(new_topics)} new topics (total={len(all_topics)}) for video_id={video_id}"
                )
            except Exception as e:
                latency_ms = int((_time.time() - t0) * 1000)
                track_llm_usage(
                    module="topic_generation_agent",
                    step_label=f"generate_topics_section_{idx}",
                    model=self.model,
                    latency_ms=latency_ms,
                    http_status=0,
                    error=str(e),
                )
                self.logger.error(f"Topic generation LLM call failed for section {idx} video_id={video_id}: {e}")
                self._log_io(
                    {
                        "type": "error",
                        "error": str(e),
                        "section_index": idx,
                    },
                    video_id=video_id,
                )

        self.logger.info(f"Topic generation completed with {len(all_topics)} unique topics for video_id={video_id}")
        return all_topics

    async def run_enriched(
        self,
        video_id: str,
        segments: List[Dict[str, Any]],
        personas: Optional[List[Dict[str, Any]]] = None,
        categories: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Combined topic generation + clustering in a single pass.
        Returns enriched topic dicts (same shape as ClusteringAgent output)
        so the caller can skip the clustering step entirely.

        Each returned dict has: title, summary, detailed_summary, combined_summary,
        segments, tags, personas, categories.
        """
        if not segments:
            self.logger.warning(f"No segments provided for enriched topic generation video_id={video_id}")
            return []

        # Fetch personas from DB if not provided
        if personas is None:
            personas = self._fetch_active_personas()
        if not personas:
            self.logger.warning(f"No active personas found for enriched topic generation video_id={video_id}")

        # Fetch categories from DB if not provided
        if categories is None:
            categories = self._fetch_active_categories()

        # Prepare transcription details
        trans_details: List[Dict[str, Any]] = []
        seg_text_lookup: Dict[int, str] = {}  # segment_id -> transcription text
        for seg in segments:
            seg_id = seg.get("segment_id", 0)
            seg_text = seg.get("transcription", "").strip()
            trans_details.append({
                "start_time": seg.get("start_time", ""),
                "end_time": seg.get("end_time", ""),
                "speaker": seg.get("speaker", ""),
                "transcription": seg_text,
                "segment_id": seg_id,
                "yt_video_id": video_id,
            })
            seg_text_lookup[seg_id] = seg_text

        # Section the transcription
        sections = self._section_transcription(trans_details)
        if not sections:
            self.logger.warning(f"No sections created for enriched topic generation video_id={video_id}")
            return []

        total_tokens = count_tokens(" ".join(s["text"] for s in sections), self.model)
        self.logger.info(
            f"Enriched mode: Sectioned {len(trans_details)} segments into {len(sections)} sections "
            f"(total_tokens={total_tokens}) for video_id={video_id}"
        )

        # Load enriched prompt
        enriched_prompt_path = os.path.join(
            os.path.dirname(self.prompt_path), "Topic_Generation_Enriched_Prompt.md"
        )
        if os.path.exists(enriched_prompt_path):
            with open(enriched_prompt_path, "r", encoding="utf-8") as f:
                system_prompt = f.read().strip()
        else:
            self.logger.warning(f"Enriched prompt not found at {enriched_prompt_path}, falling back to standard prompt")
            system_prompt = self._load_system_prompt()

        client = OpenRouterClient()
        all_enriched_topics: List[Dict[str, Any]] = []  # raw per-section results
        previous_titles: List[str] = []

        for idx, section in enumerate(sections, 1):
            section_text = section["text"]
            section_tokens = count_tokens(section_text, self.model)

            user_payload: Dict[str, Any] = {
                "transcription_section": section["segments"],
                "total_transcription_tokens": total_tokens,
                "current_section_tokens": section_tokens,
                "section_index": idx,
                "previous_topic_titles": previous_titles,
                "personas": personas or [],
                "categories": categories or ["General"],
            }

            self._log_io(
                {"type": "input_enriched", "system": system_prompt, "user": user_payload, "section_index": idx},
                video_id=video_id,
            )

            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
            ]

            t0 = _time.time()
            try:
                resp_json, raw_text = await client.complete_json(
                    messages, temperature=0.1, strict=True, caller="topic_generation_agent"
                )
                latency_ms = int((_time.time() - t0) * 1000)

                section_topics: List[Dict[str, Any]] = (
                    resp_json if isinstance(resp_json, list) else []
                )

                track_llm_usage(
                    module="topic_generation_agent",
                    step_label=f"generate_topics_enriched_section_{idx}",
                    model=self.model,
                    latency_ms=latency_ms,
                    http_status=200,
                )

                for t in section_topics:
                    if isinstance(t, dict) and t.get("title"):
                        all_enriched_topics.append(t)
                        title = t["title"].strip()
                        if title not in previous_titles:
                            previous_titles.append(title)

                self._log_io(
                    {
                        "type": "output_enriched",
                        "json": section_topics,
                        "raw": raw_text or "",
                        "accumulated_topics_count": len(all_enriched_topics),
                        "section_index": idx,
                    },
                    video_id=video_id,
                )
                self.logger.info(
                    f"Enriched section {idx} generated {len(section_topics)} topics "
                    f"(total={len(all_enriched_topics)}) for video_id={video_id}"
                )
            except Exception as e:
                latency_ms = int((_time.time() - t0) * 1000)
                track_llm_usage(
                    module="topic_generation_agent",
                    step_label=f"generate_topics_enriched_section_{idx}",
                    model=self.model,
                    latency_ms=latency_ms,
                    http_status=0,
                    error=str(e),
                )
                self.logger.error(f"Enriched topic generation failed for section {idx} video_id={video_id}: {e}")
                self._log_io({"type": "error", "error": str(e), "section_index": idx}, video_id=video_id)

        # Merge topics with same/similar titles across sections
        merged = self._merge_enriched_topics(all_enriched_topics, seg_text_lookup)
        self.logger.info(
            f"Enriched topic generation completed: {len(all_enriched_topics)} raw → {len(merged)} merged topics for video_id={video_id}"
        )
        return merged

    def _merge_enriched_topics(
        self,
        topics: List[Dict[str, Any]],
        seg_text_lookup: Dict[int, str],
    ) -> List[Dict[str, Any]]:
        """
        Merge topics with identical titles across sections.
        Combines segments, picks best summary, unions tags/personas/categories.
        Builds combined_summary from segment transcriptions.
        """
        by_title: Dict[str, List[Dict[str, Any]]] = {}
        for t in topics:
            title = (t.get("title") or "").strip()
            if not title:
                continue
            by_title.setdefault(title, []).append(t)

        merged: List[Dict[str, Any]] = []
        for title, group in by_title.items():
            # Combine segments (deduplicate by segment_id)
            seen_seg_ids = set()
            all_segments: List[Dict[str, Any]] = []
            for t in group:
                for seg in (t.get("segments") or []):
                    seg_id = seg.get("segment_id")
                    if seg_id is not None and seg_id not in seen_seg_ids:
                        seen_seg_ids.add(seg_id)
                        # Add transcription text from lookup
                        if "transcription" not in seg and seg_id in seg_text_lookup:
                            seg["transcription"] = seg_text_lookup[seg_id]
                        all_segments.append(seg)

            # Sort segments by start_time
            all_segments.sort(key=lambda s: str(s.get("start_time", "")))

            # Pick the longest detailed_summary
            detailed_summary = max(
                (t.get("detailed_summary") or "" for t in group),
                key=len,
            )
            # If multiple sections contributed, join their summaries
            if len(group) > 1:
                summaries = [t.get("detailed_summary") or "" for t in group if t.get("detailed_summary")]
                if summaries:
                    detailed_summary = " ".join(summaries)

            summary = max(
                (t.get("summary") or "" for t in group),
                key=len,
            )

            # Build combined_summary from segment transcriptions
            combined_parts = []
            for seg in all_segments:
                seg_id = seg.get("segment_id")
                text = seg.get("transcription") or (seg_text_lookup.get(seg_id, "") if seg_id is not None else "")
                if text:
                    combined_parts.append(text)
            combined_summary = " ".join(combined_parts)

            # Merge tags (keep highest score per tag)
            tag_scores: Dict[str, int] = {}
            for t in group:
                for tag in (t.get("tags") or []):
                    name = (tag.get("tag") or "").strip()
                    if name:
                        tag_scores[name] = max(tag_scores.get(name, 0), tag.get("score", 0))
            merged_tags = [{"tag": k, "score": v} for k, v in tag_scores.items()]

            # Merge personas (keep highest importance per slug)
            persona_imp: Dict[str, int] = {}
            for t in group:
                for p in (t.get("personas") or []):
                    slug = (p.get("persona") or "").strip()
                    if slug:
                        persona_imp[slug] = max(persona_imp.get(slug, 0), p.get("importance", 5))
            merged_personas = [{"persona": k, "importance": v} for k, v in persona_imp.items()]

            # Union categories
            cats = set()
            for t in group:
                for c in (t.get("categories") or []):
                    if c:
                        cats.add(c)
            merged_categories = sorted(cats) or ["General"]

            merged.append({
                "title": title,
                "summary": summary,
                "detailed_summary": detailed_summary,
                "combined_summary": combined_summary,
                "segments": all_segments,
                "tags": merged_tags,
                "personas": merged_personas,
                "categories": merged_categories,
            })

        return merged

    def _fetch_active_personas(self) -> List[Dict[str, Any]]:
        """Fetch active personas from DB."""
        if psycopg is None:
            return []
        try:
            with get_bg_connection() as conn:
                with conn.cursor(row_factory=dict_row) as cur:
                    cur.execute("SELECT slug, name, description FROM personas WHERE active IS TRUE ORDER BY slug")
                    rows = cur.fetchall() or []
            return [{"slug": r["slug"], "name": r["name"], "description": r["description"]} for r in rows if r.get("slug")]
        except Exception as e:
            self.logger.warning(f"Failed to fetch active personas: {e}")
            return []

    def _fetch_active_categories(self) -> List[str]:
        """Fetch active feed category names from DB."""
        try:
            from src.category_classifier import fetch_active_categories
            categories = fetch_active_categories()
            return [c["name"] for c in categories] if categories else ["General"]
        except Exception:
            return ["General"]

    def _section_transcription(
        self, trans_details: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """
        Divide transcription into sections based on token limits.
        Each section: {"segments": list[dict], "text": str (concatenated)}
        Accumulate whole segments; end section when adding next would exceed max_tokens,
        but ensure at least min_tokens if possible.
        """
        if not trans_details:
            return []

        sections: List[Dict[str, Any]] = []
        current_section: List[Dict[str, Any]] = []
        current_text = ""

        for seg in trans_details:
            seg_text = seg["transcription"]
            seg_tokens = count_tokens(seg_text, self.model)
            next_text = f"{current_text} {seg_text}".strip() if current_text else seg_text
            next_tokens = count_tokens(next_text, self.model)

            if (
                len(current_section) > 0
                and next_tokens > self.max_tokens
                and count_tokens(current_text, self.model) >= self.min_tokens
            ):
                # End current section if adding would exceed max and current >= min
                sections.append(
                    {
                        "segments": current_section[:],
                        "text": current_text,
                    }
                )
                current_section = [seg]
                current_text = seg_text
            else:
                # Add to current
                current_section.append(seg)
                current_text = next_text

        # Add final section if non-empty
        if current_section:
            final_tokens = count_tokens(current_text, self.model)
            if final_tokens >= self.min_tokens or len(trans_details) <= 1:
                sections.append(
                    {
                        "segments": current_section,
                        "text": current_text,
                    }
                )
            else:
                # If last section < min, merge with previous if possible
                if len(sections) > 0:
                    prev = sections.pop()
                    prev["segments"].extend(current_section)
                    prev["text"] = f"{prev['text']} {current_text}".strip()
                    sections.append(prev)
                else:
                    sections.append(
                        {
                            "segments": current_section,
                            "text": current_text,
                        }
                    )

        return sections

    def _load_system_prompt(self) -> str:
        """
        Load system prompt from self.prompt_path.
        Raises FileNotFoundError if missing.
        """
        if self.prompt_path and os.path.exists(self.prompt_path):
            with open(self.prompt_path, "r", encoding="utf-8") as f:
                text = f.read().strip()
                if text:
                    return text
        raise FileNotFoundError(f"Topic generation prompt file not found at {self.prompt_path}")

    def _log_io(self, data: Dict[str, Any], video_id: str) -> None:
        """
        Append JSON record to a daily JSONL under logs/topic_generation/YYYY-MM-DD.jsonl.
        """
        global _TG_S3_ATTEMPTED
        # Opportunistically upload yesterday's daily JSONL to S3 once per process
        if not _TG_S3_ATTEMPTED:
            try:
                _maybe_upload_previous_topic_generation_log_to_s3()
            except Exception:
                pass
            _TG_S3_ATTEMPTED = True

        log_path = _tg_daily_log_path()
        try:
            os.makedirs(os.path.dirname(log_path), exist_ok=True)
        except Exception:
            log_path = os.path.basename(log_path)  # Fallback to cwd

        record = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "video_id": video_id,
            **data,
        }
        try:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception as e:
            self.logger.warning(f"Failed to log topic generation IO for video_id={video_id}: {e}")


def _tg_daily_log_path() -> str:
    """
    Compute daily JSONL path for Topic Generation logs.
    Pattern: logs/topic_generation/YYYY-MM-DD.jsonl
    Override base dir with TOPIC_GENERATION_LOG_DIR if provided.
    """
    day = date.today().isoformat()
    base_dir = (os.getenv("TOPIC_GENERATION_LOG_DIR") or "logs/topic_generation").strip() or "logs/topic_generation"
    try:
        os.makedirs(base_dir, exist_ok=True)
    except Exception:
        pass
    return os.path.join(base_dir, f"{day}.jsonl")


def _maybe_upload_previous_topic_generation_log_to_s3() -> None:
    """
    If AWS_S3_BUCKET is set, upload yesterday's topic_generation daily JSONL to S3.
    Env:
      - AWS_S3_BUCKET (required to enable)
      - AWS_REGION / AWS_DEFAULT_REGION (optional)
      - S3_TOPIC_GENERATION_LOGS_PREFIX (default: logs/topic_generation)
      - S3_SET_PUBLIC_READ (truthy to set ACL=public-read)
      - DELETE_LOCAL_TOPIC_GENERATION_LOGS (truthy to remove yesterday's local file after successful upload)
    Soft-fail on all errors.
    """
    bucket = os.getenv("AWS_S3_BUCKET")
    if not bucket:
        return
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    prefix = (os.getenv("S3_TOPIC_GENERATION_LOGS_PREFIX", "logs/topic_generation") or "logs/topic_generation").strip("/")
    local_dir = os.getenv("TOPIC_GENERATION_LOG_DIR", "logs/topic_generation")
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
        try:
            logger.info("Uploaded topic_generation log to s3://%s/%s", bucket, s3_key)
        except Exception:
            pass
        if (os.getenv("DELETE_LOCAL_TOPIC_GENERATION_LOGS", "false").strip().lower() in {"1", "true", "yes", "on"}):
            try:
                os.remove(local_path)
                try:
                    logger.info("Deleted local topic_generation log after S3 upload: %s", local_path)
                except Exception:
                    pass
            except Exception:
                pass
    except Exception:
        try:
            logger.debug("S3 upload for topic_generation daily log failed", exc_info=True)
        except Exception:
            pass


if __name__ == "__main__":
    # Ad-hoc test runner (requires segments and video_id)
    import sys
    if len(sys.argv) < 2:
        print("Usage: python topic_generation_agent.py <video_id> [segments.json]")
        sys.exit(1)
    video_id = sys.argv[1]
    # Placeholder: load segments from file or arg
    agent = TopicGenerationAgent()
    # topics = asyncio.run(agent.run(video_id, segments))
    # print(json.dumps(topics, indent=2))
    pass
