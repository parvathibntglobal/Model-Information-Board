"""Topics and clustering from captions. OURS (LANE RULE, anooj 2026-12-14:
"start with topics and clustering captions").

The team's method, run on a video's captions instead of an audio transcript:

- **Topic generation and clustering in one pass:** the team's
  ``TopicGenerationAgent.run_enriched`` (``src/agents/topic_generation_agent.py``,
  copied unchanged) with ``prompts/Topic_Generation_Enriched_Prompt.md``. The
  transcript is cut into sections of 2,500-3,000 tokens; for each section the
  model proposes topics, each mapped to the segments that discuss it (time
  ranges), with tags, personas and categories; the team's code merges topics
  with the same title across sections. This is the team's live path: their
  separate ``ClusteringAgent`` is used in ``transcribe_api.py`` only for its
  time formatter, so it is not copied.
- **Quality gate:** the team's ``_compute_transcript_quality_score``, copied
  from ``transcribe_api.py`` (lines 30-82), and their threshold
  ``TRANSCRIPT_QUALITY_MIN_SCORE`` (default 4.0).
- **Tables and SQL:** the team's, from ``transcribe_api.py``'s path that reads
  stored segments (lines 2603-2760): ``topics``, ``video_topic_segments``,
  ``video_topic_persona_insights``, ``tags`` + ``video_topic_tags``,
  ``topic_categories``. ``transcript_source = 'srt'`` is the team's own value
  for topics made from captions (``ai_pis/module_9_3_external.py``), which
  their research module already tells apart from audio-based topics.

What is ours:

- **Segments.** The team feeds speaker turns from diarised audio. Captions are
  cues of a few seconds with no speaker, so consecutive cues are joined into
  segments of about ``CAPTION_SEGMENT_SECONDS`` (30): a segment closes at the
  first cue that starts 30 s or more after the segment's first cue. Cue text is
  kept as YouTube gave it; ``speaker`` is empty because captions carry none.
- **Checks in code before anything is stored** (the model proposes, code
  checks; a failing topic is never corrected, it is refused with its reasons
  and written to the run's report under ``var/caption_topics/``):
  title, summary and detailed summary present; at least one segment; every
  segment id is one of this video's segments (not checked: that it was in the
  section the model was shown), with its start and end time exactly as given,
  and a reason; personas only from the active list, importance 1-10;
  1-3 categories, each an active category or "General"; tags named, score
  0-100; every number written in digits in the title or summaries appears in
  the video's captions. **Not checked:** whether a summary says only what the
  captions say, and whether a segment really discusses its topic.
- **A failed section refuses the video.** The team's agent logs a section
  whose model call failed and returns the other sections' topics; stored, they
  would read as the whole video, so nothing is stored for it.
- **PORT FIX (team defects in the copied SQL):**
  1. ``summary`` gets the model's short summary. The team's insert writes
     ``detailed_summary`` into both columns, so the short one was lost.
  2. ``transcript_quality_score`` is recorded. The team computes it and never
     stores it, though the column exists (T2-5).
  3. ``transcript_source = 'srt'``, not the team's hard-coded ``'whisper'``.
  4. "General" files no category. The team's ``parse_categories_from_llm``
     assigns the first category in the table (AI Research) when nothing
     matches, and creates any unknown name as a new category; here both are
     off (``auto_create=False, require_at_least_one=False``).
  5. One transaction per video: all its passing topics are stored, or none.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "var" / "caption_topics"
TRANSCRIPT_SOURCE = "srt"

_CUE_TIME = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})"
)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")

# ---------------------------------------------------------------------------
# The team's quality gate, copied from transcribe_api.py lines 30-82, unchanged.
# ---------------------------------------------------------------------------
_FILLER_WORDS = frozenset(
    {
        "um",
        "uh",
        "er",
        "ah",
        "like",
        "you know",
        "i mean",
        "sort of",
        "kind of",
        "basically",
        "literally",
        "actually",
        "you know what i mean",
        "right",
    }
)

_DISFLUENCY_PATTERNS = re.compile(
    r"\b(um+|uh+|er+|hmm+)\b|"  # vocal hesitations
    r"\b(\w+)\s+\2\b|"  # immediate word repetition (e.g. "the the")
    r"\bi mean\b|\byou know\b|\bsort of\b|\bkind of\b",  # discourse fillers
    re.IGNORECASE,
)


def _compute_transcript_quality_score(segments: list[dict[str, Any]]) -> float:
    """
    Estimate transcript quality from proxy signals (T3-11 / Audit §12).
    Returns a score 0.0–10.0 (higher = better quality).
    Deducts points for:
      - High filler-word ratio  (up to -3 pts)
      - Repeated-word density   (up to -3 pts)
      - Short average segment   (up to -2 pts)
      - Very few unique words   (up to -2 pts)
    """
    if not segments:
        return 0.0

    all_text = " ".join(s.get("transcription", "") for s in segments).strip()
    if not all_text:
        return 0.0

    words = re.findall(r"\b\w+\b", all_text.lower())
    total_words = max(len(words), 1)

    # 1. Filler-word ratio
    filler_hits = sum(1 for w in words if w in _FILLER_WORDS)
    filler_ratio = filler_hits / total_words
    filler_penalty = min(filler_ratio * 15, 3.0)  # 20%+ ratio → full -3

    # 2. Repeated-word disfluency density
    disfl_hits = len(_DISFLUENCY_PATTERNS.findall(all_text))
    disfl_ratio = disfl_hits / total_words
    disfl_penalty = min(disfl_ratio * 20, 3.0)

    # 3. Average segment length (too short = likely bad ASR)
    avg_words_per_seg = total_words / max(len(segments), 1)
    short_penalty = max(0.0, 2.0 - (avg_words_per_seg / 10.0))  # < 20 words → penalty

    # 4. Vocabulary richness (unique words / total words)
    unique_ratio = len(set(words)) / total_words
    vocab_penalty = max(0.0, 2.0 - unique_ratio * 4.0)  # < 0.5 unique → penalty

    score = 10.0 - filler_penalty - disfl_penalty - short_penalty - vocab_penalty
    return round(max(0.0, min(10.0, score)), 1)


# ---------------------------------------------------------------------------
# Captions -> segments (ours)
# ---------------------------------------------------------------------------
def _stamp(h: str, m: str, s: str, ms: str) -> tuple[str, float]:
    text = f"{int(h):02d}:{m}:{s},{ms}"
    return text, int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def parse_srt(raw: str) -> list[dict[str, Any]]:
    """Cues in file order: start/end as HH:MM:SS,mmm, seconds, text."""
    cues: list[dict[str, Any]] = []
    for block in re.split(r"\r?\n\s*\r?\n", raw.strip()):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        for i, line in enumerate(lines):
            m = _CUE_TIME.search(line)
            if not m:
                continue
            start, start_s = _stamp(*m.groups()[:4])
            end, end_s = _stamp(*m.groups()[4:])
            text = " ".join(lines[i + 1 :]).strip()
            if text:
                cues.append(
                    {"start": start, "end": end, "start_s": start_s, "end_s": end_s, "text": text}
                )
            break
    return cues


def caption_segments(
    cues: list[dict[str, Any]], video_id: str, seconds: float
) -> list[dict[str, Any]]:
    """Join consecutive cues into segments of about ``seconds``, in the team's segment shape."""
    if seconds <= 0:
        raise ValueError("CAPTION_SEGMENT_SECONDS must be above 0")
    groups: list[list[dict[str, Any]]] = []
    for cue in cues:
        if groups and cue["start_s"] - groups[-1][0]["start_s"] < seconds:
            groups[-1].append(cue)
        else:
            groups.append([cue])
    return [
        {
            "start_time": g[0]["start"],
            "end_time": max(g, key=lambda c: c["end_s"])["end"],
            "speaker": "",
            "transcription": " ".join(c["text"] for c in g),
            "segment_id": n,
            "yt_video_id": video_id,
        }
        for n, g in enumerate(groups, 1)
    ]


def segment_seconds() -> float:
    raw = os.getenv("CAPTION_SEGMENT_SECONDS", "30")
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"CAPTION_SEGMENT_SECONDS is not a number: {raw!r}") from exc


# ---------------------------------------------------------------------------
# Checks (ours): the model proposes, code checks
# ---------------------------------------------------------------------------
def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUMBER.findall(text or "")}


@dataclass
class TopicCheck:
    title: str
    problems: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.problems


def check_topic(
    topic: Any,
    segments: list[dict[str, Any]],
    persona_slugs: set[str],
    category_names: set[str],
    caption_text: str,
) -> TopicCheck:
    if not isinstance(topic, dict):
        return TopicCheck("", ["not an object"])
    title = str(topic.get("title") or "").strip()
    chk = TopicCheck(title)
    p = chk.problems
    if not title:
        p.append("no title")
    for key in ("summary", "detailed_summary"):
        if not str(topic.get(key) or "").strip():
            p.append(f"no {key}")

    by_id = {s["segment_id"]: s for s in segments}
    segs = topic.get("segments")
    if not isinstance(segs, list) or not segs:
        p.append("no segments")
        segs = []
    for seg in segs:
        if not isinstance(seg, dict):
            p.append("a segment is not an object")
            continue
        sid = seg.get("segment_id")
        given = by_id.get(sid) if isinstance(sid, int) and not isinstance(sid, bool) else None
        if given is None:
            p.append(f"segment {sid!r} was not given")
            continue
        for key in ("start_time", "end_time"):
            if str(seg.get(key) or "").strip() != given[key]:
                p.append(f"segment {sid}: {key} {seg.get(key)!r} is not the given {given[key]!r}")
        if not str(seg.get("reasoning") or "").strip():
            p.append(f"segment {sid}: no reasoning")

    for per in topic.get("personas") or []:
        slug = str((per or {}).get("persona") or "").strip() if isinstance(per, dict) else ""
        if slug not in persona_slugs:
            p.append(f"persona {slug!r} is not an active persona")
        imp = per.get("importance") if isinstance(per, dict) else None
        if not isinstance(imp, int) or isinstance(imp, bool) or not 1 <= imp <= 10:
            p.append(f"persona {slug!r}: importance {imp!r} is not 1-10")

    cats = topic.get("categories")
    if not isinstance(cats, list) or not 1 <= len(cats) <= 3:
        p.append(f"categories must be 1-3 names, got {cats!r}")
    else:
        allowed = {c.lower() for c in category_names} | {"general"}
        for c in cats:
            if not isinstance(c, str) or c.strip().lower() not in allowed:
                p.append(f"category {c!r} is not an active category")

    for tag in topic.get("tags") or []:
        name = str((tag or {}).get("tag") or "").strip() if isinstance(tag, dict) else ""
        score = tag.get("score") if isinstance(tag, dict) else None
        if not name:
            p.append("a tag has no name")
        if not isinstance(score, int) or isinstance(score, bool) or not 0 <= score <= 100:
            p.append(f"tag {name!r}: score {score!r} is not 0-100")

    have = _numbers(caption_text)
    for key in ("title", "summary", "detailed_summary"):
        for n in sorted(_numbers(str(topic.get(key) or "")) - have):
            p.append(f"{key}: number {n} is not in the captions")
    return chk


# ---------------------------------------------------------------------------
# Persistence: the team's SQL (transcribe_api.py lines 2603-2760), PORT FIXes marked
# ---------------------------------------------------------------------------
def persist(conn, vid: str, topics: list[dict[str, Any]], quality: float) -> list[int]:
    """Store the passing topics of one video in one transaction (PORT FIX 5). Returns topic ids."""
    from src.category_classifier import parse_categories_from_llm, persist_topic_categories

    ids: list[int] = []
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT published_at FROM videos WHERE yt_video_id = %s", (vid,))
        video_row = cur.fetchone()
        published_at = video_row["published_at"] if video_row else None

        for topic_result in topics:
            title = str(topic_result.get("title") or "").strip()
            summary = str(topic_result.get("summary") or "").strip()
            detailed_summary = str(topic_result.get("detailed_summary") or "").strip()
            combined_summary = str(topic_result.get("combined_summary") or "").strip()
            segs = topic_result.get("segments", [])
            reasonings = [str(s.get("reasoning", "")).strip() for s in segs if s.get("reasoning")]
            overall_reasoning = "Grouped segments discussing the topic: " + "; ".join(reasonings)

            # PORT FIX 1-3: summary is the model's summary; quality score and
            # transcript_source='srt' are recorded.
            cur.execute(
                """
                INSERT INTO topics (source_id, source, title, summary, detailed_summary,
                                    combined_summary, reasoning, published_at,
                                    transcript_source, transcript_quality_score)
                VALUES (%s, 'youtube', %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING topic_id
                """,
                (
                    vid,
                    title,
                    summary,
                    detailed_summary,
                    combined_summary,
                    overall_reasoning,
                    published_at,
                    TRANSCRIPT_SOURCE,
                    quality,
                ),
            )
            topic_id = int(cur.fetchone()["topic_id"])
            ids.append(topic_id)

            # PORT FIX 4: no fallback category, no new categories.
            cat_ids = parse_categories_from_llm(
                topic_result.get("categories", []),
                conn=conn,
                auto_create=False,
                require_at_least_one=False,
            )
            if cat_ids:
                persist_topic_categories(cur, topic_id, cat_ids)

            for order, seg in enumerate(segs, 1):
                cur.execute(
                    """
                    INSERT INTO video_topic_segments
                        (topic_id, video_id, segment_order, start_time, end_time,
                         reasoning, transcription)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        topic_id,
                        vid,
                        order,
                        str(seg.get("start_time") or "").strip(),
                        str(seg.get("end_time") or "").strip(),
                        str(seg.get("reasoning") or "").strip(),
                        str(seg.get("transcription") or "").strip(),
                    ),
                )

            for persona in topic_result.get("personas", []):
                slug = str(persona.get("persona") or "").strip()
                importance = int(persona.get("importance"))
                verdict = "important" if importance >= 6 else "not important"
                cur.execute(
                    """
                    INSERT INTO video_topic_persona_insights
                        (topic_id, persona_slug, importance, verdict)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (topic_id, slug, importance, verdict),
                )

            for tag in topic_result.get("tags", []):
                name = str(tag.get("tag") or "").strip()
                cur.execute(
                    "INSERT INTO tags (name) VALUES (%s) "
                    "ON CONFLICT (name) DO NOTHING RETURNING id",
                    (name,),
                )
                row = cur.fetchone()
                if not row:
                    cur.execute("SELECT id FROM tags WHERE name = %s", (name,))
                    row = cur.fetchone()
                cur.execute(
                    """
                    INSERT INTO video_topic_tags (topic_id, tag_id, score) VALUES (%s, %s, %s)
                    ON CONFLICT (topic_id, tag_id) DO UPDATE
                        SET score = GREATEST(video_topic_tags.score, EXCLUDED.score)
                    """,
                    (topic_id, int(row["id"]), int(tag.get("score"))),
                )
    return ids


# ---------------------------------------------------------------------------
# One video
# ---------------------------------------------------------------------------
def _srt_path(vid: str, db_path: str | None) -> Path | None:
    if db_path and Path(db_path).is_file():
        return Path(db_path)
    canonical = ROOT / "downloads" / f"{vid}.srt"
    return canonical if canonical.is_file() else None


def quality_min() -> float:
    raw = os.getenv("TRANSCRIPT_QUALITY_MIN_SCORE", "4.0")
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"TRANSCRIPT_QUALITY_MIN_SCORE is not a number: {raw!r}") from exc


async def run_for_video(vid: str) -> dict[str, Any]:
    """Topics for one video from its captions; writes var/caption_topics/<vid>-<stamp>.json."""
    from src.agents.topic_generation_agent import TopicGenerationAgent
    from src.category_classifier import fetch_active_categories
    from src.db_pool import get_bg_connection

    report: dict[str, Any] = {
        "video": vid,
        "at": datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"),
    }
    with get_bg_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "SELECT 1 FROM topics WHERE source_id = %s AND source = 'youtube' LIMIT 1", (vid,)
        )
        if cur.fetchone():
            report["outcome"] = "skipped: topics already exist for this video"
            return report
        cur.execute("SELECT srt_path FROM videos WHERE yt_video_id = %s", (vid,))
        row = cur.fetchone()
        cur.execute("SELECT slug FROM personas WHERE active IS TRUE")
        persona_slugs = {r["slug"] for r in cur.fetchall()}
    if row is None:
        report["outcome"] = "refused: no such video"
        return report
    path = _srt_path(vid, row["srt_path"])
    if path is None:
        report["outcome"] = "refused: no caption file"
        return report

    cues = parse_srt(path.read_text(encoding="utf-8", errors="replace"))
    segments = caption_segments(cues, vid, segment_seconds())
    caption_text = " ".join(c["text"] for c in cues)
    quality = _compute_transcript_quality_score(segments)
    report.update(
        cues=len(cues),
        segments=len(segments),
        seconds_per_segment=segment_seconds(),
        words=len(caption_text.split()),
        quality_score=quality,
        quality_min=quality_min(),
    )
    if quality < quality_min():
        report["outcome"] = f"skipped: quality score {quality} below {quality_min()}"
        return _write(report)

    category_names = {c["name"] for c in (fetch_active_categories() or [])}
    agent = TopicGenerationAgent()
    # The team's agent logs a failed section and goes on, returning the other
    # sections' topics; stored, those would read as the whole video. So a
    # failed section refuses the video (its error records are watched here,
    # the team's file is unchanged).
    section_errors: list[dict[str, Any]] = []
    team_log_io = agent._log_io

    def _log_io(data: dict[str, Any], video_id: str) -> None:
        if data.get("type") == "error":
            section_errors.append(
                {"section": data.get("section_index"), "error": str(data.get("error"))[:300]}
            )
        team_log_io(data, video_id=video_id)

    agent._log_io = _log_io  # type: ignore[method-assign]
    report["sections"] = len(agent._section_transcription(segments))
    proposed = await agent.run_enriched(vid, segments)
    if section_errors:
        report["section_errors"] = section_errors
        report["outcome"] = (
            f"refused: {len(section_errors)} of {report['sections']} sections failed;"
            " nothing stored"
        )
        return _write(report)
    checks = [
        check_topic(t, segments, persona_slugs, category_names, caption_text) for t in proposed
    ]
    passing = [t for t, c in zip(proposed, checks, strict=True) if c.passed]
    report["proposed"] = len(proposed)
    report["refused"] = [{"title": c.title, "problems": c.problems} for c in checks if not c.passed]
    if passing:
        with get_bg_connection() as conn:
            report["stored_topic_ids"] = persist(conn, vid, passing, quality)
    else:
        report["stored_topic_ids"] = []
    report["outcome"] = f"{len(passing)} of {len(proposed)} proposed topics stored"
    return _write(report)


def _write(report: dict[str, Any]) -> dict[str, Any]:
    REPORTS.mkdir(parents=True, exist_ok=True)
    out = REPORTS / f"{report['video']}-{report['at']}.json"
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    report["report"] = str(out.relative_to(ROOT))
    return report
