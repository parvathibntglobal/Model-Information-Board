"""The Models hub's release strip (judge/models_hub.py `releases_view`,
/models-hub/releases): site review phase 5, part C, decided on #798.

Pinned without a database: dated models come newest first, in the order the
query gives; a model without a date is named and never given one (rule 6),
with whether it was entered by hand; a `~` routing pointer is kept out of the
strip and named, because its date is when the pointer moved; every row is
counted in `registry_models`, so the page's "N of M" adds up; the response
carries only names and dates; the route is a public read; the page says where
the date comes from and never draws an undated model in a month.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from judge import models_hub


class FakeConn:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, sql, params=()):
        assert "ORDER BY release_date DESC NULLS LAST" in sql
        return self

    def fetchall(self):
        return self.rows


ROWS = [
    ("p/new", "P: New", date(2026, 12, 19), "polled"),
    ("p/old", "P: Old", date(2025, 7, 8), "polled"),
    ("~p/latest", "P: Latest", date(2026, 12, 20), "polled"),
    ("q/tool", "Tool", None, "unpolled"),
    ("q/odd", None, None, "polled"),
]


def test_dated_undated_and_pointers_are_kept_apart():
    out = models_hub.releases_view(FakeConn(ROWS))
    assert out["registry_models"] == 5
    assert out["dated"] == [
        {"id": "p/new", "name": "P: New", "release_date": "2026-12-19"},
        {"id": "p/old", "name": "P: Old", "release_date": "2025-07-08"},
    ]
    # Rule 6: no date stays no date, and says whether it was entered by hand.
    assert out["undated"] == [
        {"id": "q/tool", "name": "Tool", "hand_entered": True},
        {"id": "q/odd", "name": "q/odd", "hand_entered": False},
    ]
    assert out["pointers"] == [{"id": "~p/latest", "name": "P: Latest"}]
    assert len(out["dated"]) + len(out["undated"]) + len(out["pointers"]) == out["registry_models"]


def test_the_response_carries_only_names_and_dates():
    out = models_hub.releases_view(FakeConn(ROWS))
    assert set(out) == {"registry_models", "dated", "undated", "pointers"}
    assert {k for m in out["dated"] for k in m} == {"id", "name", "release_date"}


def test_the_route_is_a_public_read():
    from starlette.requests import Request

    from judge import app, gate

    req = Request({"type": "http", "method": "GET", "path": "/models-hub/releases",
                   "query_string": b"", "headers": []})
    assert gate.is_public_read(req)
    assert "/models-hub/releases" in [r.path for r in app.app.routes]


def test_the_page_says_where_the_date_comes_from_and_guesses_none():
    src = (Path(__file__).resolve().parents[1] / "web" / "src" / "models" / "hub"
           / "Releases.jsx").read_text(encoding="utf-8")
    assert "the day OpenRouter" in src and "A maker can announce a model before then" in src
    assert "none is guessed" in src
    # Months are built from dated models only; the undated are listed apart.
    assert "releases?.dated" in src and "undated.map" in src
    # #808 review: a listed model shown without a link says why, so it does not
    # read as a missing link (/model-catalog/{id} 404s for it).
    assert "The board keeps a page only for a model OpenRouter lists" in src
