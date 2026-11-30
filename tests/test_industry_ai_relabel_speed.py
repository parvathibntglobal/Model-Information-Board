"""Relabel speed (2026-11-30, a #685 follow-up agreed with the team): industry terms
are asked only when their first word is in the post, the global exclusions are taken
out once per post, and the post's words are found once.

Pins that this changes NOTHING about the answer: `_found`, `domain_match` and `sieve`
give exactly what asking every term gives, in the same order, on strings built to
break the shortcut - and on every domain and group of the real contract. (The same
comparison was run on every stored post, read-only; see the PR.)
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from collect.industry_ai import config as iai_config
from collect.industry_ai.config import Terms
from collect.industry_ai.rules import (
    Item,
    _domain_match,
    _found,
    _near,
    _words_of,
    domain_match,
    has_term,
    remove,
    sieve,
    term_pattern,
)


@pytest.fixture(scope="module")
def cfg():
    return iai_config.load()


def every_term(clean: str, terms: Terms, cfg) -> list[str]:
    """`_found` before 2026-11-30: every term asked, in list order."""
    found = [t for t in terms.domain_terms if has_term(clean, t)]
    if terms.ambiguous_terms:
        words = clean.split()
        window = int(cfg.run["context_window_words"])
        for term, context in terms.ambiguous_terms.items():
            pat = term_pattern(term)
            for i, w in enumerate(words):
                if pat.fullmatch(w.strip(".,;:!?()[]\"'")) and _near(words, i, context, window):
                    found.append(term)
                    break
    return found


def every_domain(text: str, domain, cfg) -> dict | None:
    """`domain_match` before 2026-11-30."""
    clean = remove(remove(text, cfg.global_exclude), domain.terms.exclude_phrases)
    terms = every_term(clean, domain.terms, cfg)
    groups = {}
    for gkey, g in domain.groups.items():
        hit = every_term(remove(clean, g.terms.exclude_phrases), g.terms, cfg)
        if hit:
            groups[gkey] = hit
    return {"terms": terms, "groups": groups} if terms or groups else None


TERMS = Terms(
    domain_terms=("accounts payable", "e-commerce", "#fintech", "c++", "O'Reilly",
                  "3D printing", "AT&T", "KYC", "ai/ml ops", "café", "--"),
    ambiguous_terms={"claims": ("insurance", "insurer"), "bank": ("loan", "deposit")},
    exclude_phrases=(),
    queries={},
)

TRICKY = [
    "We automated Accounts-Payable and accounts_payable with Claude.",
    "E commerce, e_commerce and e-commerce teams use ChatGPT.",
    "Our #FinTech stack and C++ services; O'Reilly books on 3d printing.",
    "AT&T rolled out KYC checks with an LLM; AI/ML-ops is next. Café owners too.",
    "fooaccounts payable and xKYC and kyc_x are not words.",
    "The insurer settled claims with an LLM; the river bank flooded.",
    "Claims! The insurance team. Bank deposit automation with AI.",
    "-- a dash term -- and nothing else",
    "",
]


@pytest.mark.parametrize("text", TRICKY)
def test_found_is_every_term_on_strings_built_to_break_it(text, cfg):
    assert _found(text, TERMS, cfg) == every_term(text, TERMS, cfg)
    assert _found(text, TERMS, cfg, _words_of(text)) == every_term(text, TERMS, cfg)


def test_an_exclusion_that_splits_a_word_is_still_seen(cfg):
    # "fooBARbaz" without "BAR" is "foo baz": a word the original text did not have.
    t = replace(TERMS, domain_terms=("baz",), ambiguous_terms={})
    d = replace(next(iter(cfg.domains.values())), groups={},
                terms=replace(t, exclude_phrases=(re.compile("BAR", re.I),)))
    text = "fooBARbaz with ChatGPT"
    assert domain_match(text, d, cfg) == every_domain(text, d, cfg) == {
        "terms": ["baz"], "groups": {}}


def test_every_real_domain_and_group_gives_the_same_answer(cfg):
    # Each domain's own first terms and each group's, in one post with an AI term,
    # plus a sentence that names nothing: the full contract, both ways.
    for domain in cfg.domains.values():
        sample = list(domain.terms.domain_terms[:5]) + list(domain.terms.ambiguous_terms)[:2]
        for g in domain.groups.values():
            sample += list(g.terms.domain_terms[:3])
        text = "We use ChatGPT for " + ", ".join(sample) + ". Nothing else here."
        base = remove(text, cfg.global_exclude)
        expected = every_domain(text, domain, cfg)
        assert domain_match(text, domain, cfg) == expected, domain.key
        assert _domain_match(base, _words_of(base), domain, cfg) == expected, domain.key


def test_sieve_files_a_post_under_every_domain_it_did(cfg):
    now = datetime(2026, 11, 30, tzinfo=UTC)
    text = ("Our accounts payable team and the hospital's radiology unit both "
            "rolled out ChatGPT; the warehouse uses it for inventory.")
    it = Item(id="reddit:t3_s", platform="reddit", external_id="t3_s", url="https://e.x/s",
              title="", body=text, created_at=now - timedelta(hours=3), author_id="t2_s",
              engagement={}, domain_hints={"finance"}, query_keys={"iai:finance:reddit:q"})
    reason, matched, ai = sieve(it, cfg)
    expected = {k: m for k, d in cfg.domains.items() if (m := every_domain(text, d, cfg))}
    assert reason is None and ai
    assert matched == expected and len(matched) >= 2
