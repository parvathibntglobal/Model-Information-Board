"""Ambiguous PHRASES (iai-12, 2026-11-30, a #685 follow-up agreed with the team).

An ambiguous term counts only with one of its context words within
`run.context_window_words`. Until iai-12 the check compared ONE word at a time, so the
six phrases in the contract ("AI strategy", "image generation", ...) never matched.
Pins:
  * every ambiguous term in the contract, phrase or word, can match: a sentence with
    the term and its first context word finds it (no dead entries, rule 12);
  * a phrase needs a context word, and the window counts back from its first word and
    on from its last;
  * a hyphenated phrase matches, as every term does (rules.term_pattern), and a
    hyphenated ambiguous term keeps its spaced form (#700 review);
  * a plain one-word ambiguous term is compared exactly as before.

Every case runs on the real contract.
"""

from __future__ import annotations

import re
from dataclasses import replace

import pytest

from collect.industry_ai import config as iai_config
from collect.industry_ai.rules import _found, _is_phrase


@pytest.fixture(scope="module")
def cfg():
    return iai_config.load()


def every_ambiguous(cfg):
    for d in cfg.domains.values():
        yield d.key, d.terms
        for g in d.groups.values():
            yield f"{d.key}/{g.key}", g.terms


def test_every_ambiguous_term_in_the_contract_can_match(cfg):
    dead = []
    for where, terms in every_ambiguous(cfg):
        for term, context in terms.ambiguous_terms.items():
            only = replace(terms, domain_terms=(), ambiguous_terms={term: context})
            # As written, and spaced: a hyphen or underscore matches a space too, so
            # the spaced form must work wherever the term is (#700 review, point 1).
            for form in {term, re.sub(r"[\-_]+", " ", term)}:
                text = f"Our {context[0]} uses ChatGPT for {form} every week."
                if term not in _found(text, only, cfg):
                    dead.append(f"{where}: {form}")
    assert dead == [], f"ambiguous terms that cannot match: {dead}"


def test_the_six_phrases_are_phrases(cfg):
    phrases = {t for _, terms in every_ambiguous(cfg) for t in terms.ambiguous_terms
               if _is_phrase(t)}
    assert {"image generation", "image upscaling", "AI transformation", "AI adoption",
            "AI strategy", "AI implementation"} <= phrases


@pytest.fixture
def leaders(cfg):
    terms = cfg.domains["leaders_founders"].terms
    return replace(terms, domain_terms=(),
                   ambiguous_terms={"AI strategy": terms.ambiguous_terms["AI strategy"]})


def test_a_phrase_needs_a_context_word(cfg, leaders):
    assert _found("Our CEO set the AI strategy with ChatGPT.", leaders, cfg) == ["AI strategy"]
    assert _found("AI strategy is overrated, says a podcast.", leaders, cfg) == []


def test_the_window_counts_from_both_ends_of_the_phrase(cfg, leaders):
    # The window counts positions, as for a one-word term (`rules._near`): the context
    # word may be `window` words away, so `window - 1` words between is still near.
    window = int(cfg.run["context_window_words"])
    pad = " ".join(["word"] * (window - 1))
    assert _found(f"CEO {pad} AI strategy.", leaders, cfg) == ["AI strategy"]
    assert _found(f"AI strategy {pad} CEO.", leaders, cfg) == ["AI strategy"]
    # One more word and it is too far.
    assert _found(f"CEO {pad} word AI strategy.", leaders, cfg) == []
    assert _found(f"AI strategy {pad} word CEO.", leaders, cfg) == []


def test_a_hyphenated_or_bracketed_phrase_matches(cfg, leaders):
    assert _found("As CEO I wrote our (AI-strategy) doc.", leaders, cfg) == ["AI strategy"]


def test_a_later_occurrence_with_context_counts(cfg, leaders):
    text = ("AI strategy talk is everywhere. " + "filler " * 30
            + "Our CEO finally wrote an AI strategy.")
    assert _found(text, leaders, cfg) == ["AI strategy"]


def test_a_hyphenated_ambiguous_term_keeps_its_spaced_form(cfg):
    # #700 review, point 1: none in the contract today, but moving a hyphenated term
    # from `domain_terms` to `ambiguous_terms` must not lose "self learning".
    base = cfg.domains["finance"].terms
    only = replace(base, domain_terms=(),
                   ambiguous_terms={"self-learning": ("course", "study", "student")})
    for form in ("self-learning", "self learning", "self_learning"):
        assert _found(f"A {form} course with ChatGPT.", only, cfg) == ["self-learning"], form
    assert _found("A self learning agent with ChatGPT.", only, cfg) == []


def test_a_one_word_ambiguous_term_is_unchanged(cfg):
    finance = cfg.domains["finance"].terms
    word = next(t for t in finance.ambiguous_terms if not _is_phrase(t))
    context = finance.ambiguous_terms[word]
    only = replace(finance, domain_terms=(), ambiguous_terms={word: context})
    assert _found(f"The {context[0]} and the {word} with ChatGPT.", only, cfg) == [word]
    assert _found(f"Just the {word}, with ChatGPT.", only, cfg) == []
