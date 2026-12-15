"""MOST USEFUL FIRST (anooj, 2026-12-07; iai-16; collect/industry_ai/score.py
`order_signals_of`, `reader_text`; collect/industry_ai/pipeline.py). No database.

What these pin:
  * each order signal fires on what it names and not on its look-alikes: a first-hand
    use case, not a question or a pitch; a reasoned view, on a discussion only; a pitch,
    with a Dev.to post's stored tags never counted as a hashtag string;
  * the pipeline records a kept post's signals by NAME (the bar's and the order's) and
    records none for a dropped post (rule 6: not scored, never "no signal"); no points
    are stored (rule 3);
  * the bar never reads the order's points (rule 8: the order hides nothing).

The order itself is SQL on the stored names (judge/industry_ai/view.py
`_USEFUL_ORDER`), until the domain pages that used it were removed on 2026-12-15;
the signals are still recorded by name.

The patterns' error rates are measured on a blind pool, not here:
docs/measurements/iai-score-bar-2026-12-04.md, sections 4 and 5.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from collect.industry_ai import config as iai_config
from collect.industry_ai.pipeline import evaluate
from collect.industry_ai.rules import Item
from collect.industry_ai.score import (
    ORDER_SIGNALS,
    SIGNALS,
    below_bar,
    order_signals_of,
    reader_text,
)

NOW = datetime(2026, 12, 7, tzinfo=UTC)


@pytest.fixture(scope="module")
def cfg():
    return iai_config.load()


def osig(text, *, platform="reddit", content_type="discussion"):
    return order_signals_of(text, platform=platform, content_type=content_type)


ARGUED = ("Most enterprise AI business cases fund the build and assume the running is free. "
          "It is not, because every agent you put into production becomes a system you have to "
          "operate. The problem is that nobody budgets for the review queue, and the cost shows "
          "up a quarter later as overtime rather than as a line item. In practice the teams that "
          "do well treat an agent like a junior hire with a manager, rather than a tool with a "
          "licence, and they measure its error rate weekly.")


def test_a_first_hand_use_case_is_seen():
    assert "use_case_story" in osig("I used Claude to reconcile our supplier invoices.")
    assert "use_case_story" in osig("We asked ChatGPT to draft every refund email for a month.")
    assert "use_case_story" in osig("Three engineers used Grok to build a company in public.")


def test_a_question_a_reply_or_a_pitch_is_not_a_use_case():
    assert "use_case_story" not in osig("Has anyone used Claude to reconcile invoices?")
    assert "use_case_story" not in osig("@someone I use ChatGPT to tailor my CV.")
    assert "use_case_story" not in osig("I built this with Claude. Comment AI and I'll send it.")
    assert "use_case_story" not in osig("Claude is a model made by a lab.")  # no one did anything


def test_a_reasoned_view_counts_on_a_discussion_only():
    assert "reasoned_view" in osig(ARGUED)
    # Other types carry their own type points.
    assert "reasoned_view" not in osig(ARGUED, content_type="news")
    assert "reasoned_view" not in osig("AI is overhyped, but fine.")  # too short to argue


def test_a_plain_help_request_is_not_a_reasoned_view():
    ask = "How do I make consistent scenes in a video model? " + "My scenes drift. " * 20
    assert "reasoned_view" not in osig(ask)


def test_a_pitch_is_seen_and_a_devto_posts_tags_are_not_one():
    assert "selling_pitch" in osig("Comment AI and I'll send you the full workflow.")
    assert "selling_pitch" in osig("A new guide to AI agents, available at the link.")
    assert "selling_pitch" in osig("Building AI agents on AWS v/ @PacktPublishing")
    tags = "Monitoring an AI booking agent in production. #ai #agents #devops #observability"
    assert "selling_pitch" not in osig(tags, platform="devto")
    assert "selling_pitch" in osig(tags, platform="bluesky")


def test_every_order_signal_is_named_and_none_is_a_bar_signal():
    text = ARGUED + " I used Claude to check it. Comment AI and I'll send it."
    assert osig(text) <= set(ORDER_SIGNALS)
    assert not set(ORDER_SIGNALS) & set(SIGNALS)


def test_the_reader_text_marks_video_and_picture_text():
    assert reader_text("words", None, None) == "words"
    assert reader_text("words", " said ", "read") == "words\n[video text] said\n[picture text] read"


def _item(text, iid):
    return Item(id=iid, platform="reddit", external_id=iid.split(":", 1)[1],
                url=f"https://e.x/{iid}", title="", body=text,
                created_at=NOW - timedelta(hours=48), author_id=f"a-{iid}",
                engagement={"score": 50}, domain_hints={"finance"},
                query_keys={"iai:finance:reddit:q"})


def test_the_pipeline_records_a_kept_posts_signals_by_name(cfg):
    it = _item("Our finance team used Claude to reconcile supplier invoices before "
               "month-end close, and the accounting lead checks every match.", "reddit:t3_s1")
    r = evaluate([it], cfg, since=NOW - timedelta(days=365), now=NOW)[0][it.id]
    assert r.verdict == "kept"
    assert r.score_signals == sorted(r.score_signals), "stored sorted, so a relabel diffs"
    assert set(r.score_signals) <= set(SIGNALS) | set(ORDER_SIGNALS), "names, never points"
    assert {"use_case_story", "words_under_60"} <= set(r.score_signals)


def test_a_dropped_post_records_no_signals(cfg):
    it = _item("Nothing about the subject at all here.", "reddit:t3_s2")
    r = evaluate([it], cfg, since=NOW - timedelta(days=365), now=NOW)[0][it.id]
    assert r.verdict == "dropped" and r.score_signals is None


def test_the_bar_never_reads_the_order_points(cfg):
    assert set(cfg.score["order_points"]) == set(ORDER_SIGNALS)
    # A pitch alone, under the shipped points, is at the bar: the order's -3 hides nothing.
    assert below_bar({"selling_pitch"}, cfg.score) is False
