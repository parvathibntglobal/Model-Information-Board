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
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from collect.industry_ai import config as iai_config
from collect.industry_ai.config import Terms
from collect.industry_ai.rules import (
    _ALNUM,
    Item,
    _domain_match,
    _fold,
    _found,
    _near,
    _words_of,
    ai_terms_found,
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
    """`_found` with no shortcut: every term asked, in list order. A phrase (iai-12)
    is found in the words joined by single spaces, where a position's word index is
    the number of spaces before it - a different route from rules.py's offsets."""
    found = [t for t in terms.domain_terms if has_term(clean, t)]
    if terms.ambiguous_terms:
        words = clean.split()
        joined = " ".join(words)
        window = int(cfg.run["context_window_words"])
        for term, context in terms.ambiguous_terms.items():
            pat = term_pattern(term)
            if re.search(r"[\s\-_]", term.strip()):
                for m in pat.finditer(joined):
                    i, j = joined[:m.start()].count(" "), joined[:m.end() - 1].count(" ")
                    span = " ".join(words[max(0, i - window): j + window + 1])
                    if any(has_term(span, c) for c in context):
                        found.append(term)
                        break
                continue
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
    # #699 review: letters `re.IGNORECASE` folds to ASCII and `str.lower()` does not.
    "İnsurance claims with ChatGPT, KYC as KYC, ınsurance, inſurance.",
    "",
]


@pytest.mark.parametrize("text", TRICKY)
def test_found_is_every_term_on_strings_built_to_break_it(text, cfg):
    assert _found(text, TERMS, cfg) == every_term(text, TERMS, cfg)
    assert _found(text, TERMS, cfg, _words_of(text)) == every_term(text, TERMS, cfg)


def test_the_fold_is_the_regexs_own_case_folding():
    # Every code point the regex matches, case-insensitively, to an ASCII letter or
    # digit: `_fold` must give that same ASCII character, or the shortcut would skip a
    # term the regex matches (#699 review, point 1). Asked of the regex itself, so a
    # character nobody thought of fails here.
    for cp in range(128, sys.maxunicode + 1):
        ch = chr(cp)
        if re.fullmatch("[a-z0-9]", ch, re.IGNORECASE):
            target = next(a for a in "abcdefghijklmnopqrstuvwxyz0123456789"
                          if re.fullmatch(re.escape(a), ch, re.IGNORECASE))
            assert _fold(ch) == target, f"U+{cp:04X} folds to {_fold(ch)!r}, not {target!r}"


def test_every_first_word_in_the_contract_is_ascii(cfg):
    # The fold above covers ASCII first words only. A term whose first word is not
    # ASCII needs this test and `_RE_FOLD` looked at again.
    terms = set(cfg.all_ai_terms)
    for d in cfg.domains.values():
        for t in [d.terms] + [g.terms for g in d.groups.values()]:
            terms |= set(t.domain_terms) | set(t.ambiguous_terms)
    firsts = {t: _ALNUM.search(re.split(r"[\s\-_]+", t.strip())[0]) for t in terms}
    odd = [t for t, m in firsts.items() if m and not m.group(0).isascii()]
    assert odd == []


@pytest.mark.parametrize("text", ["İnsurance with ChatGPT", "inſurance with ChatGPT",
                                  "ınsurance with ChatGPT"])
def test_the_reviews_probe_strings_match_both_ways(text, cfg):
    t = replace(TERMS, domain_terms=("insurance", "kyc", "strasse"), ambiguous_terms={})
    assert _found(text, t, cfg) == every_term(text, t, cfg) == ["insurance"]
    # The AI-term shortcut (#690) used the same lower(): fixed with it.
    clean = remove(text, cfg.global_exclude)
    assert ai_terms_found(text, cfg) == [x for x in cfg.all_ai_terms if has_term(clean, x)]


def test_an_exclusion_that_splits_a_word_is_still_seen(cfg):
    # "fooBARbaz" without "BAR" is "foo baz": a word the original text did not have.
    t = replace(TERMS, domain_terms=("baz",), ambiguous_terms={})
    d = replace(next(iter(cfg.domains.values())), groups={},
                terms=replace(t, exclude_phrases=(re.compile("BAR", re.I),)))
    text = "fooBARbaz with ChatGPT"
    assert domain_match(text, d, cfg) == every_domain(text, d, cfg) == {
        "terms": ["baz"], "groups": {}}


def test_every_real_domain_and_group_gives_the_same_answer(cfg):
    # EVERY term of every domain and group (#699 review, point 3), in one post with
    # an AI term: the full contract, both ways, whatever shape a term has.
    for domain in cfg.domains.values():
        terms = list(domain.terms.domain_terms) + list(domain.terms.ambiguous_terms)
        for g in domain.groups.values():
            terms += list(g.terms.domain_terms) + list(g.terms.ambiguous_terms)
        text = "We use ChatGPT for " + ", ".join(terms) + ". Nothing else here."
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
