"""A model a reader can no longer call is not listed in a new price table.

Found 2026-12-25: Gemini 4 Argon was shut down on 15 December, OpenRouter went
on listing it, and new guides' price tables carried it with a price.
"""

from __future__ import annotations

from datetime import date

import pytest

import generate_sample_blogs as g

ARGON = "google/gemini-4-argon"
CARBON = "google/gemini-4-carbon"
AFTER = date(2026, 12, 25)


def row(cid, name, **kw):
    return {"canonical_id": cid, "display_name": name, "price_in": 4, "price_out": 20,
            "price_cached_read": 0.2, "advertised_context": 1048576, "retirement_date": None, **kw}


ROWS = [row(CARBON, "Gemini 4 Carbon"), row(ARGON, "Gemini 4 Argon")]


def ids(rows):
    return [r["canonical_id"] for r in rows]


def test_the_shipped_list_loads_and_holds_argon():
    e = g.retired_models()[ARGON]
    assert e["retired_on"] == date(2026, 12, 15)
    assert e["source"].startswith("https://")


def test_a_shut_down_model_is_left_out_and_named(capsys):
    assert ids(g.without_retired(ROWS, today=AFTER)) == [CARBON]
    assert ARGON in capsys.readouterr().out


def test_nothing_changes_before_the_shutdown_date():
    assert ids(g.without_retired(ROWS, today=date(2026, 12, 14))) == ids(ROWS)
    assert ARGON not in ids(g.without_retired(ROWS, today=date(2026, 12, 15)))


def test_the_model_a_post_is_about_stays_and_says_so():
    kept = g.without_retired(ROWS, keep=[ARGON], today=AFTER)
    assert ids(kept) == ids(ROWS)
    assert g.fact_name(kept[0]) == "Gemini 4 Carbon"
    assert g.fact_name(kept[1]) == "Gemini 4 Argon (shut down 2026-12-15)"
    line = g.fact_lines(kept).splitlines()[1]
    assert "RETIRED: shut down 2026-12-15." in line and "Gemini 4 Carbon" in line
    assert "shut down 2026-12-15" in g.price_table(kept)


def test_the_catalogue_date_is_read_too_and_worded_as_the_listing():
    rows = [row("openai/gpt-5-pro", "GPT-5 Pro", retirement_date=date(2026, 12, 11)),
            row("x/later", "Later", retirement_date=date(2027, 1, 5))]
    assert ids(g.without_retired(rows, today=AFTER)) == ["x/later"]
    kept = g.without_retired(rows, keep=["openai/gpt-5-pro"], today=AFTER)
    assert g.fact_name(kept[0]) == "GPT-5 Pro (off OpenRouter since 2026-12-11)"


def test_the_date_stays_out_of_the_pack_and_a_second_pass_changes_nothing():
    once = g.without_retired(ROWS, keep=[ARGON], today=AFTER)
    assert all("retirement_date" not in r for r in once)
    assert g.without_retired(once, keep=[ARGON], today=AFTER) == once


class Cur:
    """A cursor that answers the two reads `fact_sheet` makes."""

    def execute(self, sql, params=None):
        self.sql = sql

    def fetchall(self):
        return ROWS if "display_name" in self.sql else [{"canonical_id": i} for i in ids(ROWS)]


def test_both_fact_queries_read_the_date(monkeypatch):
    real = g.without_retired
    monkeypatch.setattr(g, "without_retired", lambda rows, keep=(): real(rows, keep, today=AFTER))
    assert "retirement_date" in g.GUIDE_FACTS
    cur, docs = Cur(), [{"thread_context_id": 1}]
    assert ids(g.fact_sheet(cur, {"facts": []}, docs)) == [CARBON]
    assert "retirement_date" in cur.sql
    assert ARGON in ids(g.fact_sheet(cur, {"facts": [ARGON]}, docs))


FULL = "canonical_id: a/b, now: x, source: y, checked_on: 2026-12-25"


@pytest.mark.parametrize("text, says", [
    ("version: '1.0'", "must be a list"),
    ("retired:\n  - canonical_id: a/b\n    retired_on: 2026-12-15", "lacks"),
    ("retired:\n  - {" + FULL + ", retired_on: soon}", "YYYY-MM-DD"),
    ("retired:\n" + 2 * ("  - {" + FULL + ", retired_on: 2026-12-15}\n"), "twice"),
])
def test_a_broken_list_stops_the_run(tmp_path, monkeypatch, text, says):
    f = tmp_path / "retired_models.yaml"
    f.write_text(text, encoding="utf-8")
    monkeypatch.setattr(g, "RETIRED_MODELS_FILE", f)
    with pytest.raises(g.BuildError, match=says):
        g.retired_models()
