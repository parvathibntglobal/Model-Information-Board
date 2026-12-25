"""The slop audit's writing caps (anooj, 2026-12-23).

The short-sentence gate (a sentence of 8 words or fewer in 40% of longer
paragraphs) is gone: the audit traced the paired punchlines to it. In its place
two style lines, "X, not Y" contrasts and punchline pairs, each over a cap in
blog_formats.yaml `prose`. Measured over the stored posts there; these tests pin
the behaviour, not the counts.
"""
from __future__ import annotations

import yaml

import generate_sample_blogs as g

PROSE = yaml.safe_load(g.FORMATS_FILE.read_text(encoding="utf-8"))["prose"]

LONG = "The team moved its nightly batch to the cheaper model after three weeks of trials."
PAIR = "Same facts. Different bill."


def _lines(*paras: str, start: str) -> list[str]:
    return [x for x in g._lively(list(paras), [], PROSE) if x.startswith(start)]


def test_the_short_sentence_gate_is_gone():
    assert "short_sentence_words" not in PROSE
    assert "short_sentence_paragraph_share_min" not in PROSE
    long_only = " ".join([
        LONG,
        "Every run finished inside the window the old model had needed for half the work.",
        "The reviewers then read a sample of the outputs against the previous month's.",
    ])
    assert not [x for x in g._lively([long_only] * 6, [], PROSE) if x.startswith("rhythm")]


def test_contrasts_over_the_cap_are_named():
    over = ["It is a screening signal, not a production test.",
            "It runs per request, not per token.",
            "The limit is on output, not on input.",
            "The price is per seat, not per call."]
    cap = PROSE["contrast_max"]
    v = _lines(*over[:cap + 1], start="contrasts: ")
    assert len(v) == 1
    assert v[0].startswith(f'contrasts: {cap + 1} "X, not Y" sentences (at most {cap})')
    assert "screening signal" in v[0]
    assert g.is_style(v[0])
    assert _lines(*over[:cap], start="contrasts: ") == []


def test_a_contrast_inside_a_quote_is_the_sources():
    quoted = ["One lead wrote «it is a toy, not a tool».",
              "Another wrote «per seat, not per call»."]
    assert _lines(*quoted, "It runs per request, not per token.", start="contrasts: ") == []


def test_punchline_pairs_over_the_cap_are_named():
    para = f"{LONG} {PAIR}"
    v = _lines(para, para, start="punchlines: ")
    assert len(v) == 1
    assert v[0].startswith("punchlines: 2 paragraphs end on two short sentences (at most 1)")
    assert PAIR in v[0]
    assert g.is_style(v[0])
    assert _lines(para, start="punchlines: ") == []


def test_a_quote_counts_toward_a_sentences_length():
    """Blanking the quote made 'The authors report «...».' read as short."""
    para = (f"{LONG} It might be. "
            "The authors report «a drop in latency across all of the tested settings».")
    assert _lines(para, para, start="punchlines: ") == []


def test_two_short_sentences_in_a_short_paragraph_are_not_a_pair():
    assert _lines(PAIR, PAIR, start="punchlines: ") == []


def test_the_writing_prompt_states_the_caps_and_drops_the_old_rules():
    for text in (g.SYSTEM, g.TOPIC_SYSTEM, g.GUIDE_SYSTEM):
        assert "eight words or fewer" not in text
        assert "EXACTLY 3" not in text
        assert "tldr or the first paragraph" not in text
    assert "at most once in a post" in g.SYSTEM and "at most once in a post" in g.TOPIC_SYSTEM
    assert "Never announce a turn" in g.SYSTEM
    assert "Ask the reader a real question" not in g.TOPIC_SYSTEM
