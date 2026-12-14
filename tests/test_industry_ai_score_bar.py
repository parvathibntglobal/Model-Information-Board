"""The show bar (iai-15, anooj 2026-12-04; collect/industry_ai/score.py).

What these pin:
  * each signal fires on what it names and not on its look-alikes;
  * the bar compares a sum it never returns (rule 3: no score leaves the function);
  * the contract's `score:` block is required whole, and a signal the code does not
    compute, a fraction or a missing bar is refused (rules 5, 12);
  * a kept post under the bar is FLAGGED and stays kept and counted (rule 4);
  * the AI in industries pages count a below-bar post and list it nowhere, and NO
    public page is gated by the bar until a fresh labelled pool checks it (anooj,
    2026-12-07, #719 review): not community trends, the News page's community
    posts or the Analysis writer's material.
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from collect.industry_ai import config as iai_config
from collect.industry_ai.config import CONTRACT, FLAG_NAMES, IndustryAIConfigError
from collect.industry_ai.pipeline import evaluate
from collect.industry_ai.rules import Item
from collect.industry_ai.score import SIGNALS, below_bar, signals_of

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 4, tzinfo=UTC)
SINCE = NOW - timedelta(days=365)


@pytest.fixture(scope="module")
def cfg():
    return iai_config.load()


@pytest.fixture
def raw():
    return copy.deepcopy(yaml.safe_load(CONTRACT.read_text(encoding="utf-8")))


def sig(text, *, platform="reddit", content_type="discussion", flags=(), media_kind=None,
        skip=()):
    return signals_of(text, platform=platform, content_type=content_type, flags=flags,
                      media_kind=media_kind, words_under_60_skip=skip)


# ── the signals ──────────────────────────────────────────────────────────────


def test_length_signals_are_counted_in_words():
    assert "words_under_60" in sig("word " * 59)
    assert not {"words_under_60", "words_200_plus"} & sig("word " * 60)
    assert "words_200_plus" in sig("word " * 200)


def test_a_platform_whose_stored_text_is_short_skips_the_short_post_signal(cfg):
    # A Dev.to article is stored as title + description, so its length says nothing.
    assert "devto" in cfg.score["words_under_60_skip"]
    short = "word " * 30
    assert "words_under_60" not in sig(short, platform="devto", skip={"devto"})
    assert "words_under_60" in sig(short, platform="reddit", skip={"devto"})
    assert "words_under_60" in sig(short, platform="devto", skip=())


def test_a_question_opening_is_seen_by_its_first_line_or_its_first_words():
    assert "opens_with_a_question" in sig("Is anyone using Copilot for audits?\nMore here.")
    assert "opens_with_a_question" in sig("How do you all budget GPU time for this? asking")
    assert "opens_with_a_question" not in sig("We cut review time in half. Why? Copilot.\n"
                                              "x " * 120)


def test_two_numbers_and_the_type_and_the_platform():
    s = sig("Cut close time from 9 days to 4 days.", platform="hackernews", content_type="news")
    assert {"two_numbers", "type_news", "platform_hackernews"} <= s
    assert "two_numbers" not in sig("One figure only: 40%.")
    # discussion and a platform with no point are not signals at all
    assert not {s for s in sig("plain words here") if s.startswith(("type_", "platform_"))}


def test_flags_media_and_emoji_signals():
    assert "generic_ai_only" in sig("x", flags=["generic_ai_only"])
    assert "link_post" in sig("x", media_kind="link")
    assert "link_post" not in sig("x", media_kind="image")
    assert "three_emoji" in sig("ship it \U0001F680\U0001F680\U0001F525")
    assert "three_emoji" not in sig("ship it \U0001F680\U0001F680")


def test_every_signal_the_function_can_return_is_a_named_signal():
    s = sig("Why? " + "w " * 250 + " 1 2 \U0001F680\U0001F680\U0001F680",
            platform="github", content_type="research", flags=["generic_ai_only"],
            media_kind="link")
    assert s <= set(SIGNALS)


# ── the bar ──────────────────────────────────────────────────────────────────


def test_the_bar_is_a_strict_under():
    score = {"points": {"type_news": 3, "words_under_60": -1}, "bar": 2}
    assert not below_bar({"type_news", "words_under_60"}, score,
                         watch_only=False)  # 2 is not under 2
    assert below_bar({"words_under_60"}, score, watch_only=False)
    assert below_bar(set(), {"points": {"type_news": 3}, "bar": 1},
                     watch_only=False), "no signal scores 0"


def test_the_bar_returns_a_verdict_and_never_the_points():
    assert below_bar({"type_news"}, {"points": {"type_news": 3}, "bar": 0},
                     watch_only=False) is False
    assert below_bar(set(), {"points": {"type_news": 3}, "bar": 0}, watch_only=False) is False


def test_a_watch_only_post_is_judged_without_its_platform_points():
    """iai-19 (2026-12-14): a person chose a watched post's source, so the platform
    points - fitted on keyword-found posts - are not counted for it. A keyword-found
    post keeps them. The signal is still the post's: only its points are left out."""
    score = {"points": {"type_news": 3, "platform_instagram": -2, "platform_hackernews": 2,
                        "words_under_60": -1},
             "bar": 0, "watch_leaves_out": frozenset({"platform_instagram",
                                                      "platform_hackernews"})}
    short_ig = {"words_under_60", "platform_instagram"}
    assert below_bar(short_ig, score, watch_only=False)
    assert below_bar(short_ig, score, watch_only=True)  # still a short post: -1
    assert not below_bar({"type_news", "words_under_60", "platform_instagram"}, score,
                         watch_only=True)
    assert below_bar({"type_news", "words_under_60", "platform_instagram"}, score,
                     watch_only=False) is False  # 3 - 1 - 2 = 0, not under 0
    # Hacker News's +2 goes too: a short watched HN post is judged as a short post.
    assert not below_bar({"words_under_60", "platform_hackernews"}, score, watch_only=False)
    assert below_bar({"words_under_60", "platform_hackernews"}, score, watch_only=True)


def test_the_shipped_watch_leave_out_is_every_platform_point(cfg):
    plat = {s for s in cfg.score["points"] if s.startswith("platform_")}
    assert cfg.score["watch_leaves_out"] == plat


# ── the contract ─────────────────────────────────────────────────────────────


def test_the_contract_gives_whole_points_to_known_signals(cfg):
    assert cfg.score["points"] and set(cfg.score["points"]) <= set(SIGNALS)
    assert isinstance(cfg.score["bar"], int)
    assert "below_score_bar" in FLAG_NAMES


def test_the_score_block_is_required(raw):
    del raw["score"]
    with pytest.raises(IndustryAIConfigError, match="score"):
        iai_config.parse(raw)


@pytest.mark.parametrize(
    "change, match",
    [
        (lambda s: s["points"].update(made_up_signal=1), "unknown signal"),
        (lambda s: s["points"].update(type_news=1.5), "whole number"),
        (lambda s: s["points"].update(type_news=True), "whole number"),
        (lambda s: s.update(bar=0.5), "whole number"),
        (lambda s: s.pop("bar"), "bar"),
        (lambda s: s.update(points={}), "non-empty"),
        (lambda s: s.update(threshold=1), "threshold"),
        (lambda s: s.pop("words_under_60_skip"), "words_under_60_skip"),
        (lambda s: s.update(words_under_60_skip=["dev.to"]), "unknown platform"),
        (lambda s: s.update(words_under_60_skip="devto"), "list of platforms"),
        (lambda s: s.pop("order_points"), "order_points"),
        (lambda s: s.update(order_points={}), "non-empty"),
        (lambda s: s["order_points"].update(type_news=1), "unknown signal"),
        (lambda s: s["order_points"].update(use_case_story=1.5), "whole number"),
        (lambda s: s.pop("order_leaves_out"), "order_leaves_out"),
        (lambda s: s.update(order_leaves_out="platform_bluesky"), "list of signal names"),
        (lambda s: s.update(order_leaves_out=["selling_pitch"]), "not in `points`"),
        (lambda s: s.pop("watch_leaves_out"), "watch_leaves_out"),
        (lambda s: s.update(watch_leaves_out="platform_bluesky"), "list of signal names"),
        (lambda s: s.update(watch_leaves_out=["platform_reddit"]), "not in `points`"),
    ],
)
def test_a_bad_score_block_is_refused(raw, change, match):
    change(raw["score"])
    with pytest.raises(IndustryAIConfigError, match=match):
        iai_config.parse(raw)


def test_a_signal_in_both_point_lists_is_refused(raw, monkeypatch):
    """#726 review (rule 12): the order adds `points` and `order_points`, so a name in
    both would let one silently override the other. The code's two signal lists share
    no name today, so the unknown-signal check would refuse it first; this pins the
    guard for the day a signal is computed for both."""
    from collect.industry_ai import score

    monkeypatch.setattr(score, "SIGNALS", (*score.SIGNALS, "use_case_story"))
    raw["score"]["points"]["use_case_story"] = 1
    with pytest.raises(IndustryAIConfigError, match="in both"):
        iai_config.parse(raw)


def test_the_rules_version_moved_for_the_bar(raw):
    # iai-15 brought the bar; iai-16 (2026-12-07) records each kept post's signals for
    # "most useful first" (tests/test_industry_ai_useful_first.py); iai-17 (2026-12-09)
    # the blog review's labels, AI Watch's filters and stage 7 in shadow; iai-18
    # (2026-12-11) the AI Watch run review's flags and filing by terms; iai-19
    # (2026-12-14) no platform points on a post only the watch lists found.
    assert "iai-15" in raw["versions"] and "iai-16" in raw["versions"]
    assert "iai-17" in raw["versions"] and "iai-18" in raw["versions"]
    assert raw["pipeline_version"] == "iai-19" and "iai-19" in raw["versions"]


# ── the pipeline ─────────────────────────────────────────────────────────────


def item(text, *, platform="reddit", iid):
    return Item(
        id=iid, platform=platform, external_id=iid.split(":", 1)[1], url=f"https://e.x/{iid}",
        title="", body=text, created_at=NOW - timedelta(hours=72), author_id=f"a-{iid}",
        engagement={"score": 50}, domain_hints={"finance"},
        query_keys={f"iai:finance:{platform}:q"},
    )


def test_a_short_question_is_kept_and_flagged_below_the_bar(cfg):
    q = item("Has anyone used ChatGPT to reconcile invoices in accounting?", iid="reddit:q1")
    r = evaluate([q], cfg, since=SINCE, now=NOW)[0][q.id]
    assert r.verdict == "kept", "below the bar is a flag, never a drop (rule 4)"
    assert "below_score_bar" in r.flags


def test_a_long_post_with_figures_clears_the_bar(cfg):
    text = ("Our accounting team moved invoice reconciliation to an AI agent built on "
            "Claude in March. Month-end close went from 9 days to 4 days, and the agent "
            "now matches about 80% of supplier invoices before a person looks at them. "
            "The remaining exceptions are mostly missing purchase orders, which the agent "
            "routes to the buyer with a short note. We kept a person approving every "
            "payment run, and the auditors asked for the matching log, which we now export "
            "weekly from the accounting system for them.")
    p = item(text, platform="hackernews", iid="hackernews:p1")
    r = evaluate([p], cfg, since=SINCE, now=NOW)[0][p.id]
    assert r.verdict == "kept" and "below_score_bar" not in r.flags


def test_a_short_devto_post_is_not_held_back_for_its_stored_length(cfg):
    # Same words on Dev.to and X (no points for either platform): only the length
    # signal differs, and on Dev.to it is not counted, so the post is at the bar on
    # Dev.to and one point under it on X. Evaluated one at a time: together, the
    # second would be dropped as a cross-post of the first.
    text = ("Our accounting team now uses Claude to reconcile supplier invoices before "
            "month-end close")
    d = item(text, platform="devto", iid="devto:d1")
    x = item(text, platform="x", iid="x:d1")
    rd = evaluate([d], cfg, since=SINCE, now=NOW)[0][d.id]
    rx = evaluate([x], cfg, since=SINCE, now=NOW)[0][x.id]
    assert rd.verdict == rx.verdict == "kept"
    assert "below_score_bar" not in rd.flags
    assert "below_score_bar" in rx.flags


# ── no public page reads it yet ──────────────────────────────────────────────


def test_no_public_page_is_gated_by_the_bar_until_a_fresh_pool_checks_it():
    """anooj, 2026-12-07 (#719 review point 1): the shipped points were checked only
    in sample, so the bar gates no public page - community trends, the News page's
    community posts, the Analysis writer's material - until a fresh pool, labelled
    before anyone looks at scores, has checked it. The change that records that
    check flips this test. Until then community trends keeps its type rule, so a
    `discussion` post stays unshown without the bar."""
    trends = yaml.safe_load((ROOT / "contract/community_trends.yaml").read_text(encoding="utf-8"))
    assert "below_score_bar" not in trends["show"]["hide_flags"]
    assert "discussion" not in trends["show"]["types"]
    news = yaml.safe_load((ROOT / "contract/news_sources.yaml").read_text(encoding="utf-8"))
    assert "below_score_bar" not in _find(news, "exclude_flags")

    from judge.news_reports import _POSTS_SQL

    assert "below_score_bar" not in _POSTS_SQL


def test_the_industry_ai_pages_count_below_bar_posts_and_list_them_nowhere():
    """anooj, 2026-12-07: no tab for posts below the bar. They stay stored and counted
    (the domain payload's `below_bar`, the card's posts kept); no page lists them."""
    from judge.industry_ai.view import SCOPES

    assert SCOPES == ("kept", "dropped")


def _find(node, key):
    if isinstance(node, dict):
        if key in node:
            return node[key]
        for v in node.values():
            found = _find(v, key)
            if found is not None:
                return found
    return None
