"""Community trends (judge/community_trends.py; public /ai-community, 2026-12-01).

What these pin:
  * the contract block loads and every key is required (rules 6, 12);
  * spellings fold by case and separator only; plurals join only through the
    contract's `same_as`, and the joined row is named as the contract names it;
  * a post counts once per row however many spellings it carries;
  * a term that is a model's name is not a term row, and a model row is counted by
    the board's whole-name matcher - "Claude Opus 5.5" is not "Claude Opus 5";
  * only complete days count; a day before collection began is None, never 0;
  * COUNTED AND SHOWN differ: Instagram, a flagged post and a discussion are counted
    and never shown; Reddit appears as an embed id only; the list carries no post,
    text, link or platform;
  * a model page's line tells "no name to match" from "named in no post".
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, time, timedelta

import pytest

from judge import community_trends as ct

# ── the contract and the pure parts (no database) ────────────────────────────


MEASURED = {"date": "2026-12-01", "checked": 100, "wanted": 57, "record": "docs/x.md"}


def test_the_contract_loads_and_every_key_is_required():
    r = ct.rules()
    assert r["window"]["recent_days"] >= 1 and r["show"]["types"]
    raw = {"window": {"recent_days": 7, "series_days": 30},
           "terms": {"min_posts": 5, "exclude": [], "same_as": {}},
           "show": {"per_term": 6, "hide_domains": [], "hide_flags": [], "types": ["how_to"],
                    "hide_platforms": [], "measured": MEASURED}}
    ct.rules(raw)
    for block, key in (("window", "recent_days"), ("terms", "same_as"), ("show", "types"),
                       ("show", "hide_platforms"), ("show", "measured")):
        broken = json.loads(json.dumps(raw))
        del broken[block][key]
        with pytest.raises(ct.TrendsConfigError):
            ct.rules(broken)


def test_an_empty_show_list_is_refused_rather_than_showing_nothing_silently():
    raw = {"window": {"recent_days": 7, "series_days": 30},
           "terms": {"min_posts": 5, "exclude": [], "same_as": {}},
           "show": {"per_term": 6, "hide_domains": [], "hide_flags": [], "types": [],
                    "hide_platforms": [], "measured": MEASURED}}
    with pytest.raises(ct.TrendsConfigError):
        ct.rules(raw)


def test_a_measured_record_without_its_date_is_refused():
    raw = {"window": {"recent_days": 7, "series_days": 30},
           "terms": {"min_posts": 5, "exclude": [], "same_as": {}},
           "show": {"per_term": 6, "hide_domains": [], "hide_flags": [], "types": ["how_to"],
                    "hide_platforms": [], "measured": {**MEASURED, "date": ""}}}
    with pytest.raises(ct.TrendsConfigError):
        ct.rules(raw)


def test_a_family_needs_a_word_boundary():
    """#703 review, D: "Seed" is not a family of "Seedance 2.0", nor "Gem" of "Gemini";
    "Qwen" is one of "Qwen3.8 27B" (a digit follows) and "Claude Opus" of "Claude Opus
    4.1" (its words lead the name)."""
    names = ["seedance 2.0", "gemini 2.5 flash", "qwen3.8 27b", "claude opus 4.1"]
    nw = [(ct.fold(n), [w for w in ct._WORDS.split(n) if w]) for n in names]
    assert not ct._is_family("Seed", "seed", nw)
    assert not ct._is_family("Gem", "gem", nw)
    assert ct._is_family("Qwen", "qwen", nw)
    assert ct._is_family("Claude Opus", "claudeopus", nw)
    # A term that IS a model's name is that model, never its own family.
    assert not ct._is_family("Claude Opus 4.1", "claudeopus41", nw)


def test_folding_is_case_and_separators_only():
    assert ct.fold("AI-generated") == ct.fold("AI generated") == ct.fold("ai_Generated")
    assert ct.fold("HuggingFace") == ct.fold("Hugging Face")
    assert ct.fold("LLMs") != ct.fold("LLM")  # a plural is a person's call, not a fold


def test_same_as_joins_plurals_and_exclude_drops_ai_itself():
    r = ct.rules()
    assert ct.term_id("LLMs", r) == ct.term_id("LLM", r)
    assert ct.term_id("AI", r) is None and ct.term_id("artificial intelligence", r) is None
    assert ct.term_id("tool calling", r) != ct.term_id("function calling", r)


def test_shown_posts_take_turns_by_platform_newest_first():
    t = datetime(2026, 11, 28, tzinfo=UTC)
    posts = [{"id": "r1", "platform": "reddit", "at": t},
             {"id": "r2", "platform": "reddit", "at": t + timedelta(hours=2)},
             {"id": "r3", "platform": "reddit", "at": t + timedelta(hours=3)},
             {"id": "h1", "platform": "hackernews", "at": t + timedelta(hours=1)}]
    assert [p["id"] for p in ct._in_turn(posts)] == ["r3", "h1", "r2", "r1"]


# ── on the disposable test database ──────────────────────────────────────────

TODAY = datetime.now(UTC).date()
D0 = TODAY - timedelta(days=5)          # the first observer run: not a complete day
D1, D2 = D0 + timedelta(days=1), D0 + timedelta(days=2)
D3 = D0 + timedelta(days=3)             # the latest run: not a complete day
WATCH = "watch:reddit:r/ClaudeAI"
NAMES = {"claude opus 5": "anthropic/claude-opus-5", "gpt-9 turbo": "openai/gpt-9-turbo"}
LABELS = {"anthropic/claude-opus-5": "Claude Opus 5", "openai/gpt-9-turbo": "GPT-9 Turbo"}


@pytest.fixture
def conn(test_dsn):
    from collect.db import apply_schema, connect
    from tests.conftest import assert_disposable, assert_safe_target

    assert_safe_target(test_dsn)
    connection = connect(test_dsn)
    try:
        assert_disposable(connection, test_dsn)
        connection.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        apply_schema(connection)
        connection.commit()
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _at(day, hour=12):
    return datetime.combine(day, time(hour), UTC)


def _run(conn, run_id, day, *, watch=True, status="ok", finished=True):
    """An iai_run row started at 10:00 on `day`. `finished=False` is a run cut off at
    the job's time limit: `status` stays 'running' and its queries were never written."""
    from collect.industry_ai import store

    store.start_run(conn, run_id, mode="harvest", domains=[], platforms=["reddit"],
                    pipeline_version="test")
    if finished:
        store.finish_run(conn, run_id, status=status, requests={}, quota={},
                         queries=[{"key": WATCH if watch else "iai:marketing:reddit:q"}],
                         counts={}, detail=None)
    conn.execute("UPDATE iai_run SET started_at = %s WHERE id = %s", (_at(day, 10), run_id))


def _post(conn, iid, *, day=D1, hour=12, keys=(WATCH,), title="", body="", terms=(),
          ctype="how_to", flags=("general_ai",), domains=(), verdict="kept", url=None,
          run_id="iai-1"):
    from collect.industry_ai import store
    from collect.industry_ai.rules import Item

    platform, external = iid.split(":", 1)
    store.upsert_items(conn, [Item(
        id=iid, platform=platform, external_id=external, url=url or f"https://e.x/{iid}",
        title=title, body=body, created_at=_at(day, hour), author_id=f"a-{iid}",
        query_keys=set(keys))], run_id=run_id)
    stage, reason = (None, None) if verdict == "kept" else ("sieve", "no_ai_term")
    conn.execute(
        "UPDATE iai_item SET verdict = %s, drop_stage = %s, drop_reason = %s, content_type = %s, "
        "flags = %s, domains = %s, ai_terms = %s WHERE id = %s",
        (verdict, stage, reason, ctype, list(flags), list(domains), list(terms), iid))


@pytest.fixture
def trends(conn):
    # The observer runs daily, as it does in production.
    for i, day in enumerate((D0, D1, D2, D3), 1):
        _run(conn, f"iai-{i}", day)
    _run(conn, "iai-kw", D3 + timedelta(days=1), watch=False)   # a keyword run: not the observer's
    _run(conn, "iai-bad", D3 + timedelta(days=1), status="error")
    # Two spellings of one term; a model term whose text says a DIFFERENT model; the
    # same model's name spelled another way; and a model FAMILY.
    _post(conn, "reddit:t3_a", body="Tried Claude Opus 5.5 on an AI-generated AI generated set.",
          terms=["AI-generated", "AI generated", "Claude Opus 5", "Claude-Opus-5", "Claude Opus"])
    # Five posts naming LLM in some form; only two may be shown.
    _post(conn, "reddit:t3_b", body="Claude Opus 5 wrote the LLMs harness.", terms=["LLMs"],
          hour=14)
    _post(conn, "instagram:123", body="LLM tips", terms=["LLM"])
    _post(conn, "x:999", body="LLM again", terms=["LLM"], flags=["general_ai", "low_engagement"])
    _post(conn, "hackernews:42", title="Ask HN: which LLM?", terms=["LLM"], ctype="discussion",
          day=D2)
    _post(conn, "hackernews:43", title="Show HN: an LLM eval kit", terms=["LLM"],
          ctype="tool_or_product", day=D2, url="https://news.ycombinator.com/item?id=43")
    # Not counted: a keyword query's post, a dropped post, and the first run's own day.
    _post(conn, "reddit:t3_k", terms=["LLM"], keys=("iai:marketing:reddit:q",), flags=())
    _post(conn, "reddit:t3_d", terms=["LLM"], verdict="dropped")
    _post(conn, "reddit:t3_old", terms=["LLM"], day=D0)
    conn.commit()
    return ct.compute(conn, names=NAMES, labels=LABELS)


def test_only_complete_days_count_and_earlier_days_are_not_zero(trends):
    # D3 has no run after it, so it is not whole yet; D0 is the first run's own day.
    assert trends["began"] == D1 and trends["whole"] == {D1, D2} and trends["last"] == D2
    lv = ct.list_view(trends)
    llm = next(r for r in lv["rows"] if r["key"] == "t-llm")
    by_day = {s["day"]: s["posts"] for s in llm["series"]}
    assert by_day[D0.isoformat()] is None            # before collection: not collected
    assert by_day[D1.isoformat()] == 3 and by_day[D2.isoformat()] == 2
    assert llm["previous"] is None and lv["window"]["previous_whole"] is False
    assert lv["window"]["days"] == 2 and lv["window"]["of_days"] == 7


def test_a_post_counts_once_per_row_and_a_joined_row_takes_the_contracts_name(trends):
    assert len(trends["rows"]["t-aigenerated"]["ids"]) == 1
    llm = trends["rows"]["t-llm"]
    assert llm["label"] == "LLM" and len(llm["ids"]) == 5   # "LLMs" joined to "LLM"


def test_a_models_name_is_counted_by_the_boards_matcher_never_as_a_term(trends):
    # Neither spelling of the model's name ("Claude Opus 5", "Claude-Opus-5") is a term
    # row (#703 review, point 1: compared folded, so a spelling cannot make a second row).
    assert "t-claudeopus5" not in trends["rows"]
    opus = trends["rows"]["m-anthropic-claude-opus-5"]
    assert opus["ids"] == {"reddit:t3_b"}     # t3_a says "Claude Opus 5.5"


def test_a_term_that_starts_model_names_is_a_family_row(trends):
    """#703 review, point 1: "Claude Opus" counts every version, so it is labelled a
    family, never read as one model; an ordinary term stays a term."""
    assert trends["rows"]["t-claudeopus"]["kind"] == "family"
    assert trends["rows"]["t-llm"]["kind"] == "term"


def test_the_list_is_counts_only(trends):
    lv = ct.list_view(trends)
    assert [r["key"] for r in lv["rows"]] == ["t-llm"]       # min_posts 5; the rest under it
    assert lv["under_min"] == 3 and lv["posts_counted"] == 6
    text = json.dumps(lv)
    for leak in ("reddit", "instagram", "hackernews", "https", "Show HN", "t3_", "LLMs harness"):
        assert leak not in text


def test_counted_and_shown_differ_and_the_page_gets_both(trends):
    tv = ct.term_view(trends, "t-llm")
    assert (tv["counted"], tv["passed_filters"], tv["may_show"]) == (5, 3, 2)
    kinds = sorted((s["kind"], s["platform"]) for s in tv["shown"])
    assert kinds == [("embed", "reddit"), ("link", "Hacker News")]
    embed = next(s for s in tv["shown"] if s["kind"] == "embed")
    assert set(embed) == {"kind", "platform", "post_id", "at"} and embed["post_id"] == "b"
    assert "instagram" not in json.dumps(tv) and "low_engagement" not in json.dumps(tv)


def test_a_held_back_platform_is_counted_and_never_shown(trends):
    """`show.hide_platforms` (anooj, 2026-12-01: X held back on quality). Without
    its low-engagement flag, x:999 passes every other part of the rule; held back,
    it still counts, adds nothing to what may be shown, and the page is told why."""
    assert "x" in ct.rules()["show"]["hide_platforms"]
    r = ct.rules()
    r["show"]["hide_flags"] = [f for f in r["show"]["hide_flags"] if f != "low_engagement"]
    held = ct.term_view(trends, "t-llm", r)
    assert held["counted"] == 5 and held["may_show"] == 2
    assert all(s["platform"] != "x" for s in held["shown"])
    assert held["method"]["held_back_platforms"] == ["x"]
    r["show"]["hide_platforms"] = []
    shown = ct.term_view(trends, "t-llm", r)
    assert shown["may_show"] == 3
    assert ("embed", "x") in {(s["kind"], s["platform"]) for s in shown["shown"]}


def test_an_unknown_term_is_refused(trends):
    with pytest.raises(ct.TermNotFound):
        ct.term_view(trends, "t-nothing-like-it")


def test_a_model_line_tells_no_name_from_no_posts(trends):
    assert ct.model_view(trends, "anthropic/claude-opus-5")["state"] == "ok"
    assert ct.model_view(trends, "openai/gpt-9-turbo")["state"] == "not_named"
    assert ct.model_view(trends, "nobody/unnamed")["state"] == "no_name_to_match"


def test_the_page_text_figures_come_from_the_contracts(trends):
    """#703 review, points 5 and 6: the measured precision, the retention period and
    the read-back window reach the page as data; a field nothing reads is not sent."""
    m = ct.list_view(trends)["method"]
    measured = ct.rules()["show"]["measured"]
    assert m["show_measured"] == {"date": str(measured["date"]), "checked": measured["checked"],
                                  "wanted": measured["wanted"]}
    assert m["text_cleared_after_days"] >= 1 and m["lookback_days"] >= 1
    assert "listed" not in ct.model_view(trends, "anthropic/claude-opus-5")


def TWO_DAY_WINDOW():
    """The two gap tests' dates are laid out for a 2-day read-back window, so they
    give it rather than read the contract's (2 -> 4 on 2026-12-14, #747 review):
    with 4, the run on D0+4 does read back over D1, which is right, not a gap."""
    return {**ct._industry_ai_settings(), "lookback_days": 2}


def test_a_gap_left_by_missed_runs_is_not_counted(conn):
    """#703 review, point 2: with no run in [D1 end, D1 start + lookback], D1 is not
    whole, and neither is D2; its posts count nowhere and its day reads null."""
    _run(conn, "iai-1", D0)
    _run(conn, "iai-4", D0 + timedelta(days=4))     # yesterday; nothing ran in between
    for i, day in enumerate((D1, D2, D3)):
        _post(conn, f"reddit:t3_g{i}", day=day, terms=["LLM"])
    conn.commit()
    state = ct.compute(conn, names=NAMES, labels=LABELS, settings=TWO_DAY_WINDOW())
    assert state["whole"] == {D3}
    tv = ct.term_view(state, "t-llm")
    by_day = {s["day"]: s["posts"] for s in tv["row"]["series"]}
    assert by_day[D1.isoformat()] is None and by_day[D2.isoformat()] is None
    assert by_day[D3.isoformat()] == 1 and tv["counted"] == 1
    assert tv["window"]["gaps"] == [D1.isoformat(), D2.isoformat()]


def test_a_run_cut_off_after_storing_its_posts_still_counts(conn):
    """The observer runs of 26-29 Nov 2026 were killed at the job's time limit and
    never marked ok, but stored their posts: such a run covers its read-back window.
    A keyword run that stored only keyword-found posts does not."""
    _run(conn, "iai-1", D0)
    _run(conn, "iai-k", D2, finished=False)          # cut off: status 'running'
    _run(conn, "iai-kw", D2 + timedelta(hours=1), watch=False)
    _run(conn, "iai-4", D0 + timedelta(days=4))
    _post(conn, "reddit:t3_w", day=D1, terms=["LLM"], run_id="iai-k")
    _post(conn, "reddit:t3_kw", day=D1, terms=["LLM"], keys=("iai:marketing:reddit:q",),
          flags=(), run_id="iai-kw")
    conn.commit()
    assert {s.date() for s in ct.observer_runs(conn)} == {D0, D2, D0 + timedelta(days=4)}
    state = ct.compute(conn, names=NAMES, labels=LABELS, settings=TWO_DAY_WINDOW())
    assert D1 in state["whole"] and D2 not in state["whole"]


def test_nothing_is_counted_before_two_observer_runs(conn):
    _run(conn, "iai-1", D0)
    _post(conn, "reddit:t3_a", terms=["LLM"])
    conn.commit()
    state = ct.compute(conn, names=NAMES, labels=LABELS)
    assert state["state"] == "not_collected" and ct.list_view(state)["rows"] == []


def test_generic_ai_only_does_not_hide_a_post():
    """2026-12-14 (#753; Parvathi, agreed by anooj): the page reads AI Watch posts,
    which are General AI by design, so `generic_ai_only` mostly meant "said AI, not a
    model name" there. Never measured on watched posts, so it hides nothing here
    (rule 8). Putting it back is a change that records a measurement on them."""
    assert "generic_ai_only" not in ct.rules()["show"]["hide_flags"]
