"""One model's list-price history (judge/price_history.py, /price-history):
site review phase 5, part B, decided on #798.

Pinned without a database: an empty id is refused before any query; an id the
registry does not hold says so; every observed price is a step, a move back
included, in the order observed; a row where only the cached-read price moved is
not a step; a price nobody stated stays None, never 0 (rule 6), and 0 stays 0;
the response carries only what the page reads (rule 9); the route is a public
read, outside /models/ so the catch-all model route cannot take it; the page
breaks its line on a missing price and starts at the first observation.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from judge import price_history


class FakeConn:
    def __init__(self, model=("mv1", "p/m"), rows=()):
        self.model, self.rows, self.queries = model, list(rows), []

    def execute(self, sql, params=()):
        self.queries.append(sql)
        self._sql = sql
        return self

    def fetchone(self):
        return self.model

    def fetchall(self):
        return self.rows


def at(day):
    return datetime(2026, 12, day, 6, tzinfo=UTC)


def test_an_empty_id_is_refused_before_any_query():
    conn = FakeConn()
    with pytest.raises(price_history.PriceHistoryRequestError):
        price_history.history(conn, "  ")
    assert conn.queries == []


def test_an_id_the_registry_does_not_hold_says_so():
    out = price_history.history(FakeConn(model=None), "p/none")
    assert out == {"model": None, "unknown": "p/none"}


def test_every_observed_price_is_a_step_a_move_back_included():
    rows = [(at(1), Decimal("0.15"), Decimal("0.5")),
            (at(3), Decimal("0.045"), Decimal("0.14")),
            (at(4), Decimal("0.15"), Decimal("0.5"))]
    out = price_history.history(FakeConn(rows=rows), "p/m")
    assert out == {"model": {"id": "p/m"}, "steps": [
        {"from": at(1).isoformat(), "input": 0.15, "output": 0.5},
        {"from": at(3).isoformat(), "input": 0.045, "output": 0.14},
        {"from": at(4).isoformat(), "input": 0.15, "output": 0.5}]}


def test_a_cached_read_only_move_is_not_a_step():
    rows = [(at(1), Decimal("1"), Decimal("3")), (at(2), Decimal("1"), Decimal("3"))]
    assert len(price_history.history(FakeConn(rows=rows), "p/m")["steps"]) == 1


def test_a_price_nobody_stated_stays_none_and_free_stays_zero():
    rows = [(at(1), None, None), (at(2), Decimal("0"), Decimal("0")),
            (at(3), Decimal("0.07"), None)]
    steps = price_history.history(FakeConn(rows=rows), "p/m")["steps"]
    assert [(s["input"], s["output"]) for s in steps] == [(None, None), (0.0, 0.0), (0.07, None)]


def test_a_model_never_priced_has_no_steps():
    assert price_history.history(FakeConn(rows=[]), "p/m") == {"model": {"id": "p/m"}, "steps": []}


def test_the_route_is_a_public_read_outside_models():
    from starlette.requests import Request

    from judge import app, gate

    req = Request({"type": "http", "method": "GET", "path": "/price-history",
                   "query_string": b"id=p/m", "headers": []})
    assert gate.is_public_read(req)
    paths = [r.path for r in app.app.routes]
    assert "/price-history" in paths
    assert not any(p.startswith("/models/") and "price" in p for p in paths)


def test_the_page_breaks_on_a_missing_price_and_starts_at_the_first_record():
    page = Path(__file__).resolve().parents[1] / "web" / "src" / "catalog" / "PriceHistory.jsx"
    src = page.read_text(encoding="utf-8")
    assert "if (v == null) { prev = null; continue }" in src, "a missing price breaks the line"
    assert "there is no record before that" in src
    assert "Date.parse(steps[0].from)" in src
