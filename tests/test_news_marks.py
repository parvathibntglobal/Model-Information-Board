"""News marks on a model's weekly line (judge/news_marks.py, /model-news-marks):
site review phase 6, part D (#798).

Pinned without a database: a story is marked for a model only when the model
is in the story's own list AND some headline TITLE names it (the rule measured
in docs/measurements/news-marks-model-list-check-2026-12-21.md); a model named
only in a brief is not marked; a mark carries the headline that names the
model, which need not be the lead; an undated lead says so; marks are oldest
first; a model with none gets an empty list that still states its window; the
route is a public read and refuses an empty id; the page says what a mark is,
what days it covers, and when marks are loading or could not be read.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from judge import news, news_marks

ROOT = Path(__file__).resolve().parents[1]
NAMES = {"alpha 2": "lab/alpha-2", "beta 1": "lab/beta-1", "gamma 3": "lab/gamma-3"}
PATTERN = news.name_pattern(NAMES)


def story(key, first_at, models, headlines, *, undated=False):
    return {"key": key, "title": headlines[0][0], "first_at": first_at, "lead_undated": undated,
            "sources": len(headlines), "models": [{"id": m} for m in models],
            "headlines": [{"title": t, "source_label": src} for t, src in headlines]}


VIEW = {"since": "2026-11-21T00:00:00+00:00", "days": 30, "stories": [
    # Alpha 2 in the lead's title: marked.
    story("alpha-launch", "2026-12-11T09:00:00+00:00", ["lab/alpha-2"],
          [("Lab releases Alpha 2", "Site A")]),
    # Beta 1 is in the story's list only because a brief names it: not marked.
    story("gamma-news", "2026-12-12T09:00:00+00:00", ["lab/gamma-3", "lab/beta-1"],
          [("Gamma 3 is out", "Site B")]),
    # A newsletter line naming Alpha 2 joined a story led by something else:
    # marked, with the newsletter's headline, not the lead's.
    story("other-lead", "2026-12-09T09:00:00+00:00", ["lab/alpha-2"],
          [("A new chip ships", "Site C"), ("Alpha 2, a chip, a proof", "Newsletter")],
          undated=True),
    # A title names Gamma 3, but the story's (capped) list does not hold it: not marked.
    story("capped", "2026-12-13T09:00:00+00:00", ["lab/alpha-2"],
          [("Alpha 2 against Gamma 3", "Site D")]),
]}


def test_only_a_listed_model_named_in_a_title_is_marked():
    by = news_marks.marks_by_model(VIEW, NAMES, PATTERN)
    assert sorted(by) == ["lab/alpha-2", "lab/gamma-3"]
    # oldest first
    assert [m["key"] for m in by["lab/alpha-2"]] == ["other-lead", "alpha-launch", "capped"]
    assert [m["key"] for m in by["lab/gamma-3"]] == ["gamma-news"]
    assert "lab/beta-1" not in by          # named only in a brief


def test_a_mark_carries_the_headline_that_names_the_model():
    by = news_marks.marks_by_model(VIEW, NAMES, PATTERN)
    other = next(m for m in by["lab/alpha-2"] if m["key"] == "other-lead")
    assert other["title"] == "A new chip ships"                 # the story's lead
    assert other["headline"] == "Alpha 2, a chip, a proof"      # what names the model
    assert other["headline_source"] == "Newsletter"
    assert other["undated"] is True and other["sources"] == 2


def test_no_marks_is_an_empty_list_that_states_its_window():
    built = news_marks.build(VIEW, NAMES, PATTERN)
    one = news_marks.for_model("lab/beta-1", built)
    assert one == {"model": "lab/beta-1", "since": VIEW["since"], "days": 30, "marks": []}
    assert set(news_marks.for_model("lab/alpha-2", built)["marks"][0]) == {
        "key", "title", "headline", "headline_source", "first_at", "undated", "sources"}


def test_the_route_is_a_public_read_and_refuses_an_empty_id():
    from fastapi import HTTPException
    from starlette.requests import Request

    from judge import app, gate

    req = Request({"type": "http", "method": "GET", "path": "/model-news-marks",
                   "query_string": b"", "headers": []})
    assert gate.is_public_read(req)
    assert "/model-news-marks" in [r.path for r in app.app.routes]
    with pytest.raises(HTTPException) as exc:
        app.model_news_marks(id="  ")
    assert exc.value.status_code == 400


def test_the_page_says_what_a_mark_is_and_what_it_covers():
    src = (ROOT / "web" / "src" / "follow" / "ModelPulse.jsx").read_text(encoding="utf-8")
    # A mark is a title naming the model, never "news about" it (#814 review).
    assert "a headline whose title names this model" in src
    assert "A headline that names a model is not always about it." in src
    assert "In the news" not in src
    assert "News marks are loading." in src and "The news marks could not be read." in src
    # The window comes first, so a week with no mark is not read as quiet.
    window = src.index("can carry a mark")
    assert window < src.index("● marks a week")
    assert "getUTCDay" in src                                # weeks are UTC Mondays, as POST_WEEK
    assert "disabled={!all && !k}" in src                    # a week with marks opens


def test_the_rule_cites_its_measurement():
    doc = ROOT / "docs" / "measurements" / "news-marks-model-list-check-2026-12-21.md"
    assert doc.exists()
    assert doc.name in (ROOT / "judge" / "news_marks.py").read_text(encoding="utf-8")
