"""The YouTube lane's selection on feed posts (collect/browser_feeds/selection.py).

Each test pins one step the lane takes, in the lane's own terms: Round 1's
keyword pre-score, the trusted auto-select, the model's answer as the status,
the team's merge, PORT FIX #7, lane rules 1-3, and the code-only fallback.
No database, no network.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime, timedelta

import pytest

from collect.browser_feeds import config as feeds_config
from collect.browser_feeds import selection
from collect.browser_feeds import team_scoring as team


@pytest.fixture
def cfg(tmp_path):
    base = feeds_config.load()
    sel = dataclasses.replace(
        base.selection,
        exchange_dir=str(tmp_path / "exchange"),
        trusted_accounts={"x": frozenset({"@trusted"})},
        news_accounts={"x": frozenset({"@newsdesk"})},
    )
    return dataclasses.replace(base, selection=sel)


INPUTS = {
    "interests": {"developers", "design"},
    "keywords": {"claude code workflow"},
    "read_at": "t",
    "model_terms": set(),
    "model_names": {"names": 0, "terms": 0, "read": None},
}


def _post(pid, text, author="someone", days_old=1, views=20000, likes=900, replies=40):
    when = datetime.now(UTC) - timedelta(days=days_old)
    return {
        "post_id": pid,
        "text": text,
        "author": author,
        "created_at": when.isoformat(),
        "engagement": {"views": views, "likes": likes, "replies": replies},
        "virality": {"tier": "trending"},
    }


def _record(*posts, sid="x-20261211T120000"):
    return {
        "session_id": sid,
        "platform": "x",
        "seed_accounts": ["@followed"],
        "posts": list(posts),
    }


def _reply(cfg, sid, n, decisions):
    _, path = selection.exchange_paths(cfg.selection, sid, n)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"decisions": decisions}), encoding="utf-8")


def _decision(pid, status, ai=5, **scores):
    s = {k: 0 for k in team.SIGNALS} | {"ai_relevance": ai} | scores
    return {
        "videoId": pid,
        "status": status,
        "scores": s,
        "composite_score": 5.0,
        "reason": "r",
        "rationale": "x",
    }


def test_the_contract_carries_the_lanes_numbers():
    s = feeds_config.load().selection
    assert (s.chunk_size, s.round1_select_at, s.round3_overturn_min_ai) == (20, 0.55, 8)
    assert (s.age_full_days, s.age_min_factor, s.retention_days) == (7, 0.5, 60)
    assert (s.news_min_importance, s.duplicate_similarity) == (80, 0.80)


def test_round1_matches_a_short_keyword_only_as_a_whole_word(cfg):
    said = selection.as_video(_post("1", "He said it would fail"), "x", cfg.selection, set(), set())
    ai = selection.as_video(_post("2", "Our AI agents fixed it"), "x", cfg.selection, set(), set())
    assert selection.round1(said, set(), cfg.selection) == (0.0, "SKIPPED")
    assert selection.round1(ai, set(), cfg.selection)[1] == "SELECTED"


def test_without_a_reply_the_request_is_written_and_the_code_composite_decides(cfg):
    rec = _record(_post("1", "Claude wrote the migration and the tests passed"))
    out = selection.select_session(rec, cfg, INPUTS, set())
    prompt, _ = selection.exchange_paths(cfg.selection, rec["session_id"], 1)
    assert prompt.exists() and "multi-signal video selection agent" in prompt.read_text(
        encoding="utf-8"
    )
    assert out["requests"] == {"written": 1, "answered": 0, "waiting": 1}
    assert rec["posts"][0]["selection"]["answered_by"] == "fallback"


def test_the_models_answer_is_the_status(cfg):
    rec = _record(_post("1", "Claude wrote the migration"), _post("2", "AI is everywhere now"))
    # Statuses the prompt's own rule agrees with (a breaking one: the test below).
    _reply(
        cfg,
        rec["session_id"],
        1,
        [_decision("1", "SKIPPED", ai=3), _decision("2", "SELECTED", ai=9)],
    )
    selection.select_session(rec, cfg, INPUTS, set())
    got = {p["post_id"]: p["selection"] for p in rec["posts"]}
    assert got["1"]["status"] == "SKIPPED" and got["2"]["status"] == "SELECTED"
    assert got["1"]["answered_by"] == cfg.selection.answered_by


def test_port_fix_7_keeps_a_round1_skip_below_ai_8(cfg):
    rec = _record(
        _post("1", "The bakery opened a second shop"), _post("2", "The bakery runs on GPT now")
    )
    _reply(
        cfg,
        rec["session_id"],
        1,
        [_decision("1", "SELECTED", ai=6, virality=9), _decision("2", "SELECTED", ai=9)],
    )
    selection.select_session(rec, cfg, INPUTS, set())
    got = {p["post_id"]: p["selection"] for p in rec["posts"]}
    assert got["1"]["round1"]["status"] == "SKIPPED"
    assert got["1"]["status"] == "SKIPPED" and got["1"]["breakdown"]["round1_skip_kept"]
    assert got["2"]["status"] == "SELECTED"


def test_port_fix_7_lets_a_round1_skip_through_at_ai_8(cfg):
    rec = _record(_post("1", "The bakery opened a second shop"))
    _reply(cfg, rec["session_id"], 1, [_decision("1", "SELECTED", ai=8)])
    selection.select_session(rec, cfg, INPUTS, set())
    assert rec["posts"][0]["selection"]["status"] == "SELECTED"


def test_a_trusted_account_is_selected_without_the_model_and_keeps_it(cfg):
    rec = _record(_post("1", "A long walk today", author="trusted"))
    selection.select_session(rec, cfg, INPUTS, set())
    s = rec["posts"][0]["selection"]
    assert (s["status"], s["answered_by"], s["round1"]["status"]) == (
        "SELECTED",
        "trusted",
        "SKIPPED",
    )
    assert not selection.exchange_paths(cfg.selection, rec["session_id"], 1)[0].exists()


def test_a_news_account_is_skipped_below_80(cfg):
    rec = _record(_post("1", "OpenAI ships a new model", author="newsdesk"))
    _reply(cfg, rec["session_id"], 1, [_decision("1", "SELECTED", ai=9)])
    selection.select_session(rec, cfg, INPUTS, set())
    s = rec["posts"][0]["selection"]
    assert s["status"] == "SKIPPED" and s["breakdown"]["news_channel_skipped"]
    assert s["channel_type"] == "media_outlet"


def test_the_merge_takes_the_higher_virality_and_caps_old_news(cfg):
    video = selection.as_video(_post("1", "x", days_old=40), "x", cfg.selection, set(), set())
    got = selection.merge(
        _decision("1", "SELECTED", ai=7, virality=2, breaking_news=9, content_velocity=9),
        video,
        {"virality_score": 6.0, "user_interest_score": 0.0},
    )
    assert got["signals"]["virality"] == 6.0
    assert got["signals"]["breaking_news"] == 1 and got["signals"]["content_velocity"] == 2


def test_lane_rule_1_lowers_an_older_posts_score(cfg):
    rec = _record(
        _post("1", "Claude wrote it", days_old=1), _post("2", "Claude wrote it too", days_old=33)
    )
    _reply(
        cfg,
        rec["session_id"],
        1,
        [_decision("1", "SELECTED", ai=9), _decision("2", "SELECTED", ai=9)],
    )
    selection.select_session(rec, cfg, INPUTS, set())
    fresh, old = (p["selection"]["breakdown"] for p in rec["posts"])
    assert fresh["age_factor"] == 1.0 and 0.5 < old["age_factor"] < 1.0


def test_a_post_without_a_date_is_not_aged(cfg):
    p = _post("1", "Claude wrote it")
    p["created_at"] = None
    rec = _record(p)
    selection.select_session(rec, cfg, INPUTS, set())
    assert rec["posts"][0]["selection"]["breakdown"]["age_unknown"] is True


def test_lane_rule_3_keeps_one_of_the_same_text_from_two_accounts(cfg):
    text = "Anthropic released Claude Opus 5.5 today with a longer context window and faster tools"
    a = _record(_post("1", text, author="first"), sid="x-20261211T100000")
    b = _record(_post("2", text, author="trusted"), sid="x-20261211T110000")
    for rec in (a, b):
        _reply(cfg, rec["session_id"], 1, [_decision(rec["posts"][0]["post_id"], "SELECTED", ai=9)])
        selection.select_session(rec, cfg, INPUTS, set())
    changed = selection.resolve_duplicates([a, b], cfg.selection)
    assert [r["session_id"] for r in changed] == ["x-20261211T100000"]
    assert a["posts"][0]["selection"]["status"] == "SKIPPED"
    assert a["posts"][0]["selection"]["breakdown"]["duplicate_of"] == ["x-20261211T110000", "2"]
    assert b["posts"][0]["selection"]["status"] == "SELECTED"


def test_a_reply_that_leaves_a_post_out_falls_back_for_that_post(cfg):
    rec = _record(_post("1", "Claude wrote it"), _post("2", "GPT wrote it"))
    _reply(cfg, rec["session_id"], 1, [_decision("1", "SELECTED", ai=9)])
    selection.select_session(rec, cfg, INPUTS, set())
    assert rec["posts"][1]["selection"]["answered_by"] == "fallback (not in the reply)"


def test_the_prompt_is_the_teams_after_our_note():
    text = selection.prompt_text()
    assert text.startswith("NOTE FOR THIS RUN (ours, not the team's)")
    assert "SELECT if ANY single signal >= 7" in text
    ours, team_part = text.split("You are a multi-signal video selection agent.", 1)
    assert "INDUSTRY NOTE (ours" in ours and "INDUSTRY NOTE" not in team_part


def test_the_contract_carries_our_two_additions():
    s = feeds_config.load().selection
    assert s.round3_overturn_min_interest == 8
    assert s.model_names_drop_leading == ("claude",)


def test_model_name_terms_strip_tags_keep_stems_and_drop_a_leading_vendor_word():
    terms = selection.model_name_terms(
        ["Muse Ember 1.1 (free)", "Gemini 4 Neon", "Claude Opus 5.5", "Nano Banana Pro", "GLM 5"],
        ("claude",),
    )
    assert {"muse ember 1.1", "gemini 4 neon", "gemini 4", "claude opus 5.5", "opus 5.5"} <= terms
    assert "nano banana pro" not in terms  # no digit: the lane's rule
    assert "glm 5" in terms and "5" not in terms  # a bare version is never a term


def test_round1_selects_a_post_that_names_a_registry_model(cfg):
    v = selection.as_video(
        _post("1", "Nano Banana 3 is an upgrade for web designers"),
        "x",
        cfg.selection,
        set(),
        set(),
    )
    terms = selection.model_name_terms(["Nano Banana 3"], ())
    assert selection.round1(v, set(), cfg.selection)[1] == "SKIPPED"
    assert selection.round1(v, terms, cfg.selection)[1] == "SELECTED"


def test_port_fix_7_lets_a_round1_skip_through_on_the_models_user_interest(cfg):
    rec = _record(
        _post("1", "How do you make copy sound natural?"), _post("2", "Our bakery's new loaf")
    )
    _reply(
        cfg,
        rec["session_id"],
        1,
        [
            _decision("1", "SELECTED", ai=2, user_interest=8),
            _decision("2", "SELECTED", ai=2, user_interest=7),
        ],
    )
    out = selection.select_session(rec, cfg, INPUTS, set())
    got = {p["post_id"]: p["selection"] for p in rec["posts"]}
    assert got["1"]["status"] == "SELECTED"
    assert got["1"]["breakdown"]["round1_skip_overturned_by_interest"] == 8
    assert got["2"]["status"] == "SKIPPED" and got["2"]["breakdown"]["round1_skip_kept"]
    assert (out["round1_skips_overturned_by_interest"], out["round1_skips_kept"]) == (1, 1)


def test_the_code_pre_score_of_user_interest_does_not_overturn(cfg):
    words = ["developers", "design", "copy", "sales", "growth"]
    rec = _record(_post("1", " ".join(words)))
    _reply(cfg, rec["session_id"], 1, [_decision("1", "SELECTED", ai=2, virality=9)])
    selection.select_session(rec, cfg, INPUTS | {"interests": set(words)}, set())
    s = rec["posts"][0]["selection"]
    assert s["signals"]["user_interest"] >= 8  # the code's persona-word count
    assert s["status"] == "SKIPPED"


def test_a_reply_to_an_older_prompt_is_not_read(cfg, tmp_path, monkeypatch):
    rec = _record(_post("1", "Claude wrote the migration"))
    _reply(cfg, rec["session_id"], 1, [_decision("1", "SKIPPED", ai=9)])
    new = tmp_path / "prompt.txt"
    new.write_text(selection.prompt_text() + "\nA changed line.", encoding="utf-8")
    monkeypatch.setattr(selection, "PROMPT_PATH", new)
    out = selection.select_session(rec, cfg, INPUTS, set())
    assert out["requests"] == {"written": 1, "answered": 0, "waiting": 1}
    assert rec["posts"][0]["selection"]["answered_by"] == "fallback"


def test_a_selection_count_name_the_parser_does_not_give_is_refused():
    raw = __import__("yaml").safe_load(feeds_config.CONFIG_PATH.read_text(encoding="utf-8"))
    raw["selection"]["engagement"]["reddit"]["views"] = ["views"]
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    assert any("engagement.reddit" in p for p in e.value.problems)


# --- Rule 2's condition 3 (Phase C): code checks every answer and corrects none.


@pytest.mark.parametrize(
    "bad",
    [
        {"status": "MAYBE"},
        {"scores": {"ai_relevance": 11}},
        {"scores": {"ai_relevance": 7.5}},
        {"scores": {"ai_relevance": True}},
        {"scores": None},
    ],
)
def test_an_answer_code_cannot_read_is_invalid_and_falls_back(cfg, bad):
    rec = _record(_post("1", "Claude wrote the migration"))
    d = _decision("1", "SELECTED", ai=9)
    if "scores" in bad and bad["scores"] is not None:
        d["scores"] = d["scores"] | bad["scores"]
    else:
        d |= bad
    _reply(cfg, rec["session_id"], 1, [d])
    out = selection.select_session(rec, cfg, INPUTS, set())
    s = rec["posts"][0]["selection"]
    assert s["answered_by"] == "fallback (invalid answer)"
    assert s["breakdown"]["invalid"]  # the reasons, stored
    assert "model_user_interest" not in s["breakdown"]
    assert out["invalid_answers"] == 1


def test_a_status_that_breaks_the_prompts_rule_yields_to_the_rule_and_is_counted(cfg):
    rec = _record(_post("1", "Claude wrote the migration"), _post("2", "Claude fixed the build"))
    _reply(
        cfg,
        rec["session_id"],
        1,
        [_decision("1", "SKIPPED", ai=9), _decision("2", "SELECTED", ai=9)],
    )
    out = selection.select_session(rec, cfg, INPUTS, set())
    got = {p["post_id"]: p["selection"] for p in rec["posts"]}
    # ai 9 alone gives SELECTED by the prompt's own rule: code's rule decides.
    assert got["1"]["status"] == "SELECTED"
    assert got["1"]["breakdown"]["model_status"] == "SKIPPED"  # kept, beside it
    assert got["1"]["breakdown"]["disagrees_with_prompt_rule"] is True
    assert "disagrees_with_prompt_rule" not in got["2"]["breakdown"]
    assert "model_status" not in got["2"]["breakdown"]
    assert out["disagrees_with_prompt_rule"] == 1


def test_a_session_has_one_decider_only_once_no_post_is_left_to_the_fallback(cfg):
    rec = _record(_post("1", "Claude wrote the migration"), _post("2", "Claude fixed the build"))
    out = selection.select_session(rec, cfg, INPUTS, set())  # no reply yet
    assert out["round3_complete"] is False
    _reply(cfg, rec["session_id"], 1, [_decision("1", "SELECTED", ai=9)])  # leaves post 2 out
    out = selection.select_session(rec, cfg, INPUTS, set())
    assert out["round3_complete"] is False
    _reply(
        cfg,
        rec["session_id"],
        1,
        [_decision("1", "SELECTED", ai=9), _decision("2", "SELECTED", ai=9)],
    )
    assert selection.select_session(rec, cfg, INPUTS, set())["round3_complete"] is True


def test_the_prompt_rule_is_the_prompts_own_sentences_and_weights():
    text = selection.prompt_text()
    assert "SELECT if ANY single signal >= 7" in text
    assert "SELECT if composite weighted score >= 5.0 out of 10" in text
    assert team.SELECT_SINGLE_SIGNAL_THRESHOLD == 7
    assert selection.PROMPT_RULE_COMPOSITE == 5.0 * 10  # _composite's 0-100 scale
    formula = (
        "composite = 0.25*ai + 0.25*virality + 0.15*user_interest + 0.15*breaking_news"
        " + 0.10*channel + 0.05*sentiment + 0.05*velocity"
    )
    assert formula in text
    assert list(selection.TEAM_WEIGHTS.values()) == [0.25, 0.25, 0.15, 0.15, 0.10, 0.05, 0.05]
    zero = dict.fromkeys(team.SIGNALS, 0)
    assert selection.prompt_rule_status(zero | {"virality": 7}) == "SELECTED"
    # 0.25*6 + 0.25*6 + 0.15*6 + 0.15*6 = 4.8, so 48 of 100: below the bar.
    four = zero | dict.fromkeys(("ai_relevance", "virality", "user_interest", "breaking_news"), 6)
    assert selection.prompt_rule_status(four) == "SKIPPED"
    assert selection.prompt_rule_status(four | {"channel_quality": 2}) == "SELECTED"  # 50


# --- Condition 8: industry posts.


def test_an_industry_post_is_selected_with_the_models_own_interest_at_the_bar(cfg):
    words = ["developers", "design", "copy", "sales", "growth"]  # 5 distinct: pre-score >= 8
    rec = _record(
        _post("1", "Claude wrote the migration for our design team"),
        _post("2", "Claude fixed the build"),
        _post("3", " ".join(words) + " Claude"),
        _post("4", "Claude reviewed the deploy"),
    )
    _reply(
        cfg,
        rec["session_id"],
        1,
        [
            _decision("1", "SELECTED", ai=9, user_interest=8),
            _decision("2", "SELECTED", ai=9, user_interest=7),
            # The code's pre-score is high here; the model's own is not: not counted.
            _decision("3", "SELECTED", ai=9, user_interest=3),
            # Answered SKIPPED, but interest 9 alone selects by the prompt's rule:
            # code's rule decides, so it is SELECTED and counts.
            _decision("4", "SKIPPED", ai=2, user_interest=9),
            _decision("5", "SKIPPED", ai=2, user_interest=6),
        ],
    )
    rec["posts"].append(_post("5", "Claude renamed the files"))
    out = selection.select_session(rec, cfg, INPUTS | {"interests": set(words)}, set())
    got = {p["post_id"]: p["selection"] for p in rec["posts"]}
    assert got["1"]["breakdown"]["model_user_interest"] == 8
    assert got["3"]["signals"]["user_interest"] >= 8  # merged with the code's pre-score
    assert got["4"]["status"] == "SELECTED" and got["4"]["breakdown"]["model_status"] == "SKIPPED"
    assert got["5"]["status"] == "SKIPPED"
    # 1 and 4 count; 2 is below the bar, 3 is high by code only, 5 SKIPPED.
    assert out["industry"] == 2
    lines = selection.report_lines(out)
    assert any("industry posts" in x and ": 2 of 5" in x for x in lines)
