"""A question keyword is answered in the opening and asked in full where a reader
sees a question (#829 review, Parvathi, 2026-12-22).

The opening rule says "answer it, never quote it" ("Claude Code is ..."), and the
keyword check wanted "what is Claude Code" word for word in the tldr or the first
paragraph, so the cheapest pass was quoting the search. For "what is", "what
are" and "how does/do" keywords the opening now needs the SUBJECT, and the full
question is required in the description and the first FAQ question. Every other
keyword is still required in full, in order, in the opening.
"""
from __future__ import annotations

import pytest

import generate_sample_blogs as g

ANSWER = ("Claude Code is a command-line coding agent that edits a repository and runs tools. "
          "Teams use it through shared settings, rule files and hooks, and they ration its "
          "quota by hand when several people share one plan, which is why the usage meter "
          "matters more to a lead than to one developer.")

KEYWORD_FIELDS = ("tldr or first paragraph", "faq[0].question", "description")


def _essay(kw: str, tldr: str, first_par: str,
           first_q: str | None = None, description: str | None = None) -> dict:
    if description is None:
        description = f"{kw.capitalize()}? A short answer."
    if first_q is None:
        first_q = f"{kw.capitalize()}?"
    return {
        "title": "t",
        "description": description,
        "tldr": tldr,
        "keywords": [kw],
        "sections": [{"heading": "h", "paragraphs": [first_par]}],
        "faq": [{"question": first_q, "answer": ANSWER},
                {"question": "How do teams share it?", "answer": ANSWER},
                {"question": "Does it cost more than it looks?", "answer": ANSWER}],
    }


def _keyword_problems(essay: dict, kw: str) -> list[str]:
    v = g.seo_violations(essay, {"primary": kw, "title_names": []})
    return [x for x in v if x.startswith(KEYWORD_FIELDS)]


def _has(problems: list[str], start: str) -> bool:
    return any(x.startswith(start) for x in problems)


@pytest.mark.parametrize("kw, subject", [
    ("what is Claude Code", "Claude Code"),
    ("what are AI coding agents", "AI coding agents"),
    ("how does memory work in AI agents", "memory in AI agents"),
    ("how does AI video generation work", "AI video generation"),
    ("What is OpenAI Codex?", "OpenAI Codex"),
])
def test_the_handled_forms_name_their_subject(kw, subject):
    assert g.keyword_subject(kw) == subject


@pytest.mark.parametrize("kw", [
    "Claude Opus 5 vs GPT-6 Sol", "GLM 5.3 Flash review", "best AI model for multimodal",
    "how to make LLM inference faster", "why do LLMs hallucinate", "can LLMs write unit tests",
    "how confident are LLMs in their answers",
])
def test_other_keywords_have_no_subject_and_stay_whole(kw):
    assert g.keyword_subject(kw) is None


def test_an_opening_that_answers_the_question_passes():
    kw = "what is Claude Code"
    e = _essay(kw, "Claude Code is a command-line coding agent, and its team work runs on notes.",
               "On a team, one early sign of Claude Code at work is a handoff note.")
    assert _keyword_problems(e, kw) == []


def test_an_opening_without_the_subject_still_fails():
    kw = "what is Claude Code"
    e = _essay(kw, "A command-line coding agent whose team work runs through notes.",
               "On a team, one early sign of the agent at work is a handoff note.")
    assert _has(_keyword_problems(e, kw), "tldr or first paragraph: must name 'Claude Code'")


def test_the_full_question_is_still_required_in_the_first_faq_question():
    kw = "what is Claude Code"
    e = _essay(kw, "Claude Code is a command-line coding agent.", "Claude Code runs in a terminal.",
               first_q="How do teams use it?")
    assert _has(_keyword_problems(e, kw), "faq[0].question: must ask the primary keyword")


def test_the_full_question_is_still_required_in_the_description():
    kw = "what is Claude Code"
    e = _essay(kw, "Claude Code is a command-line coding agent.", "Claude Code runs in a terminal.",
               description="Claude Code on a team: notes, quota and a meter.")
    assert _has(_keyword_problems(e, kw), "description: must contain the primary keyword")


def test_a_how_does_keyword_passes_on_its_subject():
    kw = "how does memory work in AI agents"
    e = _essay(kw, "Memory in AI agents lives outside the session, in files the next one reads.",
               "Picture a signpost that still points at a folder that moved.")
    assert _keyword_problems(e, kw) == []


def test_a_keyword_that_is_not_a_question_still_needs_every_word_in_order():
    kw = "Claude Opus 5 vs GPT-6 Sol"
    e = _essay(kw, "Claude Opus 5 is the safer pick for long refactors.",
               "Teams that moved saw fewer stalls.",
               description="Claude Opus 5 vs GPT-6 Sol in production.")
    assert _has(_keyword_problems(e, kw), "tldr or first paragraph: must contain the primary")
    e["tldr"] = "Claude Opus 5 vs GPT-6 Sol: pick by workload, not by benchmark."
    assert _keyword_problems(e, kw) == []
