# ruff: noqa: E501 - each test sentence is kept whole on one line so it reads as one post.
"""Content types, re-cut in iai-13 (2026-12-01) from anooj's 300 hand-labelled posts.

Every changed or added type pattern gets one sentence that must take the type and one
that must not. The sentences are written for these tests, never copied from a post.
What the changes are and how they were measured:
docs/measurements/iai-type-labels-2026-12-01.md.
"""

from __future__ import annotations

import pytest

from collect.industry_ai import config as iai_config
from collect.industry_ai.rules import content_type_of


@pytest.fixture(scope="module")
def cfg():
    return iai_config.load()


def typed(cfg, text, platform="reddit"):
    return content_type_of(text, platform, cfg)[0]


def test_the_rules_version_is_bumped_for_the_type_change(cfg):
    import yaml

    from collect.industry_ai.config import CONTRACT

    raw = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    # iai-13 is the type change's bump; a later rules change moves the current
    # version on (iai-14, 2026-12-04) and must not erase iai-13's record.
    assert "iai-13" in raw["versions"]
    assert int(raw["pipeline_version"].removeprefix("iai-")) >= 13
    assert raw["pipeline_version"] in raw["versions"]


# ── how-to ───────────────────────────────────────────────────────────────────

def test_a_question_asking_how_to_is_not_a_how_to(cfg):
    assert typed(cfg, "How to make my local LLM answer faster? It takes a minute per reply.") == "discussion"
    assert typed(cfg, "I'm still confused about how to build anything with ChatGPT") != "how_to"


def test_how_to_that_teaches_is_still_a_how_to(cfg):
    assert typed(cfg, "Here is how to set up Claude Code with a project memory file, in four steps.") == "how_to"


def test_a_question_answered_with_steps_is_a_how_to(cfg):
    assert typed(cfg, "How to summarise a PDF with ChatGPT in a minute?\n1. Upload it 2. Ask for a summary") == "how_to"


def test_of_course_is_not_a_course(cfg):
    assert typed(cfg, "Of course the new Gemini model is better at maths than the old one.") != "how_to"
    assert typed(cfg, "A free course on building agents with LangChain, from zero.") == "how_to"


def test_a_post_opening_on_a_numbered_list_of_advice_is_a_how_to(cfg):
    assert typed(cfg, "7 evaluation metrics for an LLM classifier, and when each one misleads you") == "how_to"
    # ...but a count in the middle of a post is not a list of advice.
    assert typed(cfg, "Our ChatGPT pipeline reported 3 rules passing, which was wrong.") != "how_to"


# ── news ─────────────────────────────────────────────────────────────────────

def test_an_acquisition_naming_ai_is_news(cfg):
    assert typed(cfg, "Acme Corp acquired a small AI startup that reads insurance forms.") == "news"
    # The sentence must name AI: a plain acquisition is not this lane's news.
    assert typed(cfg, "Acme Corp acquired a bakery chain in Ohio.") != "news"


def test_a_funding_round_naming_ai_is_news(cfg):
    assert typed(cfg, "The startup raised $12M to build AI agents for accountants.") == "news"
    assert typed(cfg, "The bakery raised $12M from local investors.") != "news"


def test_a_roll_out_is_news_and_hires_is_not(cfg):
    assert typed(cfg, "Google is rolling out the Gemini app to schools next week.") == "news"
    # "hires" was dropped: in the posts read it was the noun or a job post.
    assert typed(cfg, "Three new hires asked me how our ChatGPT workflow works") != "news"


def test_a_weekly_roundup_and_a_news_tag_are_news(cfg):
    assert typed(cfg, "This week in AI: a new Claude model, a Gemini update and an MCP spec.") == "news"
    assert typed(cfg, "A hospital moves its scheduling to an AI assistant #news") == "news"


def test_replacing_yourself_with_ai_is_not_news(cfg):
    assert typed(cfg, "You don't need to replace yourself with AI, you need fewer meetings.") != "news"


def test_the_review_counter_examples_are_not_news(cfg):
    """#703 review, point 4 (Parvathi's sentences), and one more found re-reading."""
    assert typed(cfg, "I spent a week in AI Studio building prompts.") != "news"
    assert typed(cfg, "Should I raise $2M for my AI startup?") != "news"
    assert typed(cfg, "In training, an artificial intelligence acquires statistical regularities from data.") != "news"
    assert typed(cfg, "Applied Systems acquires Tailwind, an AI tool for insurance brokers.") == "news"


def test_acquired_and_acquisition_of_need_a_name_too(cfg):
    """#703 review, C: the learning sense of all three words (her sentences), and the
    business sense, which names what was bought."""
    assert typed(cfg, "The model acquired reasoning skills from RL with Claude.") != "news"
    assert typed(cfg, "Acquisition of language by an AI model is still an open question.") != "news"
    assert typed(cfg, "Expedia acquired the AI trip-planning tool Layla in July.") == "news"
    assert typed(cfg, "After its acquisition of Vlex, Clio is betting on AI.") == "news"


# ── tool or product ──────────────────────────────────────────────────────────

def test_a_release_in_the_makers_words_is_a_tool(cfg):
    assert typed(cfg, "Our open AI speech model is out. Download the model weights from the page.") == "tool_or_product"
    # The sentence must name AI: without it, "is out" is any release of anything.
    assert typed(cfg, "Our new garden catalogue is out.") != "tool_or_product"
    assert typed(cfg, "The new AI image library is now available, MIT licensed.") == "tool_or_product"


def test_being_out_for_a_walk_is_not_a_release(cfg):
    assert typed(cfg, "I let the AI agent refactor while I was out for a walk with my family.") != "tool_or_product"


def test_live_coding_is_not_a_release_but_live_on_is(cfg):
    """#703 review, point 4: "are live coding" and "live streaming" are not releases."""
    assert typed(cfg, "We are live coding with Claude tonight.") != "tool_or_product"
    assert typed(cfg, "The team is live streaming an AI agent demo.") != "tool_or_product"
    assert typed(cfg, "Our AI review tool is now live on the marketplace.") == "tool_or_product"
