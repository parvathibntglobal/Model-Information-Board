"""The writer's prompt states the limits the checks apply, once (2026-12-08).

A 49-post batch written that day hit two contradictions on every post: the
prompt said no sentence over 30 words while the reported-style checks refuse
one over 25 (blog_rules.yaml), and the tool schema said "2 to 5" visuals for
every format while the STRUCTURE text gave the format's own range. Each cost a
check round. Pinned here, for every format in blog_formats.yaml:
- the prompt names the binding sentence limit and never a looser one;
- in the reported style it also names the average the checks hold;
- the schema's visuals range is the format's own.
"""
from __future__ import annotations

import re

import pytest

import generate_sample_blogs as g

CFG = g.load_formats()
FORMATS = [dict(f, prose=CFG["prose"]) for f in CFG["formats"]]


@pytest.mark.parametrize("fmt", FORMATS, ids=[f["key"] for f in FORMATS])
def test_the_prompt_states_the_binding_sentence_limit_and_no_looser_one(fmt):
    cap, avg = g.sentence_limits(fmt)
    system = g.system_for(fmt)
    if g.newsroom_style() == "reported":
        system = g.reported_system(system)
        lim = g.newsroom()["limits"]
        assert cap == min(fmt["prose"]["sentence_max"], lim["sentence_max_words"])
        assert avg == lim["sentence_average_words"]
        assert f"an average of at most {avg}" in system
    assert f"none runs over {cap}" in system
    stated = {int(n) for n in re.findall(r"(?:none (?:runs )?over|none runs past) (\d+)", system)}
    assert stated == {cap}, f"the prompt states {sorted(stated)}; the checks apply {cap}"


def test_the_binding_limit_is_the_lower_of_the_two_files_in_the_reported_style(monkeypatch):
    fmt = dict(FORMATS[0], prose=dict(CFG["prose"], sentence_max=30))
    monkeypatch.setattr(g, "newsroom_style", lambda: "reported")
    monkeypatch.setattr(g, "newsroom", lambda: {"limits": {"sentence_max_words": 25,
                                                          "sentence_average_words": 16}})
    assert g.sentence_limits(fmt) == (25, 16)
    monkeypatch.setattr(g, "newsroom_style", lambda: "quoted")
    assert g.sentence_limits(fmt) == (30, None)


@pytest.mark.parametrize("fmt", FORMATS, ids=[f["key"] for f in FORMATS])
def test_the_schema_asks_for_the_formats_own_number_of_visuals(fmt):
    lo, hi = fmt["blocks"]["visuals"]
    desc = g.tool_for(fmt)["function"]["parameters"]["properties"]["visuals"]["description"]
    assert desc.startswith(f"{lo} to {hi} ")
    assert f"holds {lo} to {hi} for the" in g.system_for(fmt)
