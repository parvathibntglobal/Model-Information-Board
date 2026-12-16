"""Our lane's selection rules (src/agents/lane_rules.py), anooj 2026-12-11. No database."""

from datetime import UTC, datetime, timedelta

import pytest
import src.agents.lane_rules as lr

NOW = datetime(2026, 12, 11, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    """Settings come from the defaults in lane_rules, never a database."""
    import src.settings_provider as sp

    monkeypatch.setattr(sp, "get_setting_value", lambda *a, **k: None)
    for k in (
        "AGE_FULL_SCORE_DAYS",
        "AGE_MIN_FACTOR",
        "VIDEO_RETENTION_DAYS",
        "NEWS_CHANNEL_MIN_IMPORTANCE",
        "DUPLICATE_TITLE_SIMILARITY",
        "PODCAST_INTERVIEW_FACTOR",
        "HOME_MIN_AI_RELEVANCE",
    ):
        monkeypatch.delenv(k, raising=False)


def ago(days):
    return NOW - timedelta(days=days)


# 1. Age factor --------------------------------------------------------------


@pytest.mark.parametrize("days,factor", [(0, 1.0), (7, 1.0), (60, 0.5), (400, 0.5)])
def test_age_factor_ends(days, factor):
    assert lr.age_factor(ago(days), NOW) == (factor, days)


def test_age_factor_falls_in_a_line_between():
    f20, _ = lr.age_factor(ago(20), NOW)
    f40, _ = lr.age_factor(ago(40), NOW)
    assert 1.0 > f20 > f40 > 0.5
    assert lr.age_factor(ago(33), NOW)[0] == pytest.approx(1 - 0.5 * 26 / 53, abs=1e-3)


def test_unknown_upload_date_is_not_decayed():
    assert lr.age_factor(None, NOW) == (None, None)
    r = [{"yt_video_id": "a", "importance_score": 60, "breakdown": {}}]
    assert lr.apply_age_decay(r, {"a": {"published_at": None}}) == 0
    assert r[0]["importance_score"] == 60 and r[0]["breakdown"]["age_unknown"] is True


def test_apply_age_decay_records_before_and_factor():
    r = [{"yt_video_id": "a", "importance_score": 80, "breakdown": {}}]
    lr.apply_age_decay(r, {"a": {"published_at": datetime.now(UTC) - timedelta(days=60)}})
    assert r[0]["importance_score"] == 40.0
    assert (
        r[0]["breakdown"]["importance_before_age"] == 80 and r[0]["breakdown"]["age_factor"] == 0.5
    )


# 2. News channels -----------------------------------------------------------


def _res(score, status="SELECTED"):
    return {
        "yt_video_id": "n",
        "importance_score": score,
        "final_status": status,
        "reason": "",
        "breakdown": {},
    }


def test_news_channel_below_bar_is_skipped():
    r = [_res(79.9)]
    assert lr.skip_news_channels(r, {"n": {"channel_type": "media_outlet"}}) == 1
    assert r[0]["final_status"] == "SKIPPED" and r[0]["reason"].startswith("Skipped: news channel")


def test_news_channel_at_bar_stays_and_other_types_untouched():
    r = [_res(80)]
    assert lr.skip_news_channels(r, {"n": {"channel_type": "media_outlet"}}) == 0
    r2 = [_res(10)]
    assert lr.skip_news_channels(r2, {"n": {"channel_type": None}}) == 0
    assert r2[0]["final_status"] == "SELECTED"


# 3. Duplicates --------------------------------------------------------------


def v(vid, ch, title, score, trust="unknown", days=1):
    return {
        "yt_video_id": vid,
        "yt_channel_id": ch,
        "title": title,
        "importance_score": score,
        "trust_tag": trust,
        "published_at": ago(days),
    }


T = "Claude Code full course for beginners 2026"


def test_alike_titles_from_two_channels_group_but_one_channel_does_not():
    rows = [
        v("a", "c1", T, 50),
        v("b", "c2", T + "!", 50),
        v("c", "c1", T, 50),
        v("d", "c3", "Bitcoin price", 50),
    ]
    groups = lr.duplicate_groups(rows, 0.80)
    assert len(groups) == 1 and {r["yt_video_id"] for r in groups[0]} == {"a", "b", "c"}
    assert lr.duplicate_groups([v("a", "c1", T, 1), v("c", "c1", T, 1)], 0.80) == []


def test_trusted_kept_unless_another_scores_strictly_higher():
    t, o = v("t", "c1", T, 60, "trusted"), v("o", "c2", T, 60)
    assert lr.pick_kept([t, o]) is t  # equal score: trusted
    o2 = v("o", "c2", T, 61)
    assert lr.pick_kept([t, o2]) is o2  # strictly higher: the other
    assert lr.pick_kept([t, v("o", "c2", T, 59)]) is t


def test_no_trusted_keeps_highest_then_earlier_upload():
    a, b = v("a", "c1", T, 70, days=5), v("b", "c2", T, 70, days=2)
    assert lr.pick_kept([a, b]) is a
    assert lr.pick_kept([a, v("c", "c3", T, 71)])["yt_video_id"] == "c"


def test_keyword_search_drops_results_60_days_or_older_with_the_teams_parser():
    from src.storage import PostgresStorage

    texts = [
        "4 days ago",
        "1 month ago",
        "8 weeks ago",
        "2 months ago",
        "9 weeks ago",
        "1 year ago",
        "Streamed 3 weeks ago",
        None,
        "sometime",
    ]
    items = [{"videoId": str(i), "publishedTimeText": t} for i, t in enumerate(texts)]
    kept, too_old, undated = lr.fresh_search_items(items, PostgresStorage._parse_relative_time)
    assert [k["publishedTimeText"] for k in kept] == [
        "4 days ago",
        "1 month ago",
        "8 weeks ago",
        "Streamed 3 weeks ago",
        None,
        "sometime",
    ]
    assert (too_old, undated) == (3, 2)


def test_keyword_age_limit_is_the_retention_setting(monkeypatch):
    monkeypatch.setenv("VIDEO_RETENTION_DAYS", "30")

    def parse(t):
        return NOW - timedelta(days=int(t))

    items = [{"publishedTimeText": "29"}, {"publishedTimeText": "30"}]
    kept, too_old, _ = lr.fresh_search_items(items, parse, now=NOW)
    assert [k["publishedTimeText"] for k in kept] == ["29"] and too_old == 1


# 4. Podcasts and interviews ------------------------------------------------


def _one(fmt, feed_type="HOME", score=60, title="Building agents"):
    r = [{"yt_video_id": "a", "importance_score": score, "format": fmt, "breakdown": {}}]
    counts = lr.apply_podcast_priority(r, {"a": {"feed_type": feed_type, "title": title}})
    return counts["raised"], r[0]


@pytest.mark.parametrize("fmt", ["podcast", "interview", "educational", " Podcast "])
@pytest.mark.parametrize("feed_type", ["HOME", "SUBSCRIPTION", "KEYWORD"])
def test_podcast_or_interview_from_the_three_sources_scores_one_and_a_half(fmt, feed_type):
    raised, r = _one(fmt, feed_type)
    assert raised == 1 and r["importance_score"] == 90.0
    assert r["breakdown"]["importance_before_format"] == 60
    assert r["breakdown"]["format_factor"] == 1.5
    assert r["breakdown"]["format"] == fmt.strip().lower()


@pytest.mark.parametrize("feed_type", ["HISTORY_COLLECTION", "NEW_TO_YOU", None])
def test_other_sources_are_recorded_but_not_raised(feed_type):
    """The label is checked on every source (#757 review), raised on three."""
    raised, r = _one("podcast", feed_type, title="The AI podcast, episode 4")
    assert raised == 0 and r["importance_score"] == 60
    assert r["breakdown"] == {"format": "podcast", "format_title_words": ["podcast", "episode"]}


def test_unknown_labels_are_counted_on_every_source():
    r = [
        {"yt_video_id": "a", "importance_score": 60, "format": None, "breakdown": {}},
        {"yt_video_id": "b", "importance_score": 60, "breakdown": {}},
        {"yt_video_id": "c", "importance_score": 60, "format": "podcast", "breakdown": {}},
    ]
    vm = {
        "a": {"feed_type": "HISTORY_COLLECTION"},
        "b": {"feed_type": "HOME"},
        "c": {"feed_type": "KEYWORD"},
    }
    assert lr.apply_podcast_priority(r, vm) == {"raised": 1, "unknown": 2}


def test_other_format_is_recorded_and_not_raised():
    raised, r = _one("other")
    assert raised == 0 and r["importance_score"] == 60
    assert r["breakdown"]["format"] == "other"


@pytest.mark.parametrize("fmt", [None, "", "talk", 3])
def test_a_missing_or_unknown_label_raises_nothing_and_says_so(fmt):
    raised, r = _one(fmt, title="My podcast with a researcher")
    assert raised == 0 and r["importance_score"] == 60
    assert r["breakdown"]["format_unknown"] is True
    assert "format" not in r["breakdown"]


def test_title_words_are_recorded_and_decide_nothing():
    raised, r = _one("other", title="Episode 12: in conversation with a founder")
    assert raised == 0
    assert r["breakdown"]["format_title_words"] == ["episode", "conversation"]
    raised, r = _one("interview", title="Ship faster with agents")
    assert raised == 1 and r["breakdown"]["format_title_words"] == []


def test_the_raise_is_capped_at_100():
    raised, r = _one("podcast", score=80)
    assert raised == 1 and r["importance_score"] == 100.0
    assert r["breakdown"]["importance_before_format"] == 80


def test_the_factor_is_a_setting(monkeypatch):
    monkeypatch.setenv("PODCAST_INTERVIEW_FACTOR", "2")
    assert _one("interview", score=30)[1]["importance_score"] == 60.0


def test_the_model_sees_each_videos_source_and_the_priority():
    """The prompt prefers podcasts/interviews only from the three sources, so the
    payload must carry feedType, and the prompt must name the rule's sources."""
    from pathlib import Path

    from src.agents.multi_signal_selection_agent import build_llm_payload

    item = build_llm_payload([{"yt_video_id": "a", "feed_type": "KEYWORD"}], {})[0]
    assert item["feedType"] == "KEYWORD"
    prompt = (
        Path(__file__).resolve().parents[2] / "prompts" / "multi_signal_selection_prompt.txt"
    ).read_text(encoding="utf-8")
    assert "feedType HOME, SUBSCRIPTION or KEYWORD only" in prompt
    assert '"format": "podcast" | "interview" | "educational" | "other"' in prompt
    assert set(lr.FORMATS) == {"podcast", "interview", "educational", "other"}
    assert set(lr.PRIORITY_SOURCES) == {"HOME", "SUBSCRIPTION", "KEYWORD"}


def test_a_news_channel_podcast_still_needs_the_full_news_bar():
    """Rule 4 runs AFTER rule 2 (anooj, 2026-12-15, #757 review), in the agent's
    order: a news channel's podcast at 60 is skipped even though 60 x 1.5 = 90."""
    import inspect

    import src.agents.multi_signal_selection_agent as agent

    src_text = inspect.getsource(agent.run_multi_signal_selection)
    assert src_text.index("skip_news_channels(all_results") < src_text.index(
        "apply_podcast_priority(all_results"
    )
    r = [
        {
            "yt_video_id": "a",
            "importance_score": 60,
            "format": "podcast",
            "final_status": "SELECTED",
            "breakdown": {},
        }
    ]
    vm = {"a": {"feed_type": "HOME", "title": "x", "channel_type": "media_outlet"}}
    assert lr.skip_news_channels(r, vm) == 1 and r[0]["final_status"] == "SKIPPED"
    lr.apply_podcast_priority(r, vm)
    assert r[0]["importance_score"] == 90.0 and r[0]["final_status"] == "SKIPPED"


# 5. A Home video needs AI as its subject ------------------------------------


def _home(ai, feed_type="HOME", status="SELECTED"):
    r = [{"yt_video_id": "a", "final_status": status, "reason": "the model's",
          "signals": {"ai_relevance": ai, "virality": 9}, "breakdown": {}}]
    counts = lr.home_needs_ai(r, {"a": {"feed_type": feed_type}})
    return counts, r[0]


@pytest.mark.parametrize("ai", [0, 2, 4])
def test_a_home_video_not_about_ai_is_skipped_with_the_reason(ai):
    counts, r = _home(ai)
    assert counts == {"skipped": 1, "unknown": 0}
    assert r["final_status"] == "SKIPPED" and r["breakdown"] == {}
    assert f"AI relevance {ai}" in r["reason"] and "Home needs 5" in r["reason"]


@pytest.mark.parametrize("ai", [5, 7, 10])
def test_a_home_video_about_ai_stays_as_the_model_answered(ai):
    counts, r = _home(ai)
    assert counts == {"skipped": 0, "unknown": 0}
    assert r["final_status"] == "SELECTED" and r["reason"] == "the model's"


@pytest.mark.parametrize("feed_type", ["SUBSCRIPTION", "KEYWORD", "HISTORY_COLLECTION", None])
def test_other_sources_are_not_touched_by_the_home_rule(feed_type):
    counts, r = _home(0, feed_type)
    assert counts == {"skipped": 0, "unknown": 0} and r["final_status"] == "SELECTED"


def test_a_skipped_home_video_is_left_alone():
    counts, r = _home(0, status="SKIPPED")
    assert counts["skipped"] == 0 and r["reason"] == "the model's"


@pytest.mark.parametrize("ai", [None, "7", True])
def test_a_missing_ai_score_is_counted_never_read_as_zero(ai):
    counts, r = _home(ai)
    assert counts == {"skipped": 0, "unknown": 1}
    assert r["final_status"] == "SELECTED" and r["breakdown"] == {}


def test_the_prompt_does_not_tell_the_model_where_the_home_bar_is():
    """#776 review: a model told the bar can score a video it wants at exactly 5."""
    from pathlib import Path

    prompt = (
        Path(__file__).resolve().parents[2] / "prompts" / "multi_signal_selection_prompt.txt"
    ).read_text(encoding="utf-8")
    home = prompt[prompt.index("Home (feedType HOME)") : prompt.index("Format (always given")]
    assert "5" not in home and "code skips" not in home


def test_the_home_bar_is_a_setting(monkeypatch):
    monkeypatch.setenv("HOME_MIN_AI_RELEVANCE", "8")
    assert _home(7)[0]["skipped"] == 1


def test_the_home_rule_runs_after_the_news_bar_and_before_the_raise():
    """A Home video skipped for not being about AI must not be raised as a podcast."""
    import inspect

    import src.agents.multi_signal_selection_agent as agent

    src_text = inspect.getsource(agent.run_multi_signal_selection)
    news = src_text.index("skip_news_channels(all_results")
    home = src_text.index("home_needs_ai(all_results")
    assert news < home < src_text.index("apply_podcast_priority(all_results")
