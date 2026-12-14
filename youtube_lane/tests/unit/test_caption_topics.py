"""Caption topics (OURS): caption segments and the checks on the model's topics. No database."""

import pytest
from src.agents import caption_topics as ct

SRT = """1
00:00:01,000 --> 00:00:04,000
We trained the model on 1,200 hours

2
00:00:03,500 --> 00:00:09,000
of speech in 22 languages.

3
00:00:31,000 --> 00:00:35,500
Next, the tokenizer.
"""


def _segments():
    return ct.caption_segments(ct.parse_srt(SRT), "vid", 30)


def _topic(**over):
    t = {
        "title": "Training a speech model on 1,200 hours in 22 languages",
        "summary": "The speaker describes the training data.",
        "detailed_summary": "They trained on 1200 hours of speech across 22 languages.",
        "segments": [
            {
                "segment_id": 1,
                "start_time": "00:00:01,000",
                "end_time": "00:00:09,000",
                "reasoning": "data",
            }
        ],
        "tags": [{"tag": "speech", "score": 80}],
        "personas": [{"persona": "researcher", "importance": 7}],
        "categories": ["AI Research"],
    }
    t.update(over)
    return t


def _check(topic):
    caption = " ".join(c["text"] for c in ct.parse_srt(SRT))
    return ct.check_topic(topic, _segments(), {"researcher"}, {"AI Research", "Software"}, caption)


def test_cues_join_into_segments_by_start_time():
    segs = _segments()
    assert [s["segment_id"] for s in segs] == [1, 2]
    assert segs[0]["start_time"] == "00:00:01,000"
    assert segs[0]["end_time"] == "00:00:09,000"  # the latest end in the group
    assert (
        segs[0]["transcription"] == "We trained the model on 1,200 hours of speech in 22 languages."
    )
    assert segs[0]["speaker"] == "" and segs[0]["yt_video_id"] == "vid"
    assert segs[1]["start_time"] == "00:00:31,000"


def test_segment_seconds_must_be_positive():
    with pytest.raises(ValueError):
        ct.caption_segments(ct.parse_srt(SRT), "vid", 0)


def test_a_good_topic_passes():
    assert _check(_topic()).problems == []


def test_general_category_is_allowed():
    assert _check(_topic(categories=["General"])).passed


def test_segment_must_be_given_with_its_times():
    bad = _topic(
        segments=[
            {
                "segment_id": 1,
                "start_time": "00:00:02,000",
                "end_time": "00:00:09,000",
                "reasoning": "x",
            },
            {"segment_id": 9, "start_time": "", "end_time": "", "reasoning": "x"},
        ]
    )
    problems = _check(bad).problems
    assert any("start_time" in p for p in problems)
    assert any("segment 9" in p for p in problems)


def test_unknown_persona_category_and_bad_scores_are_refused():
    bad = _topic(
        personas=[{"persona": "pilot", "importance": 11}],
        categories=["Space"],
        tags=[{"tag": "x", "score": 101}],
    )
    problems = " | ".join(_check(bad).problems)
    assert "'pilot' is not an active persona" in problems
    assert "is not 1-10" in problems
    assert "'Space' is not an active category" in problems
    assert "is not 0-100" in problems


def test_number_not_in_captions_is_refused():
    problems = _check(_topic(summary="They used 3,000 hours.")).problems
    assert problems == ["summary: number 3000 is not in the captions"]


def test_missing_parts_are_refused():
    problems = _check({"title": "", "segments": [], "categories": []}).problems
    assert "no title" in problems and "no summary" in problems and "no segments" in problems


def test_team_quality_score_copy_is_unchanged_on_a_clean_text():
    segs = [{"transcription": " ".join(f"word{i}" for i in range(25))}]
    assert ct._compute_transcript_quality_score(segs) == 10.0
    assert ct._compute_transcript_quality_score([]) == 0.0
