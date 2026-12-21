"""The Models hub's backend (judge/models_hub.py, judge/benchmarks.py chart_axes).

Pure functions, no database. What these pin: the hub cuts the Reports page's
view without re-ordering or adding a number (rule 3), every threshold comes
from the contract (rule 12), and the scatter's values are exactly the charted
values the benchmarks page shows - nothing averaged, ranked or blended.
"""

from __future__ import annotations

import pytest

from judge import benchmarks, models_hub


def _model(key, voices, group="working"):
    return {"key": key, "canonical": f"p/{key}", "label": f"P: {key}", "voices": voices,
            "reports": voices + 1, "split": {"positive": voices, "negative": 0, "neutral": 1,
                                             "both": 0}, "group": group}


def test_the_contract_loads_and_every_key_is_required(monkeypatch):
    r = models_hub.rules()
    assert r["models_per_job"] >= 1
    import judge.config as cfg
    assert r["grid_lean_margin"] >= 0
    monkeypatch.setattr(cfg, "_read", lambda name: {"panel_max": 5})
    with pytest.raises(ValueError, match="models_hub.yaml"):
        models_hub.rules()
    # The lean margin has no default in code (rule 12), and 0 is allowed.
    full = {k: v for k, v in r.items() if k != "grid_lean_margin"}
    monkeypatch.setattr(cfg, "_read", lambda name: full)
    with pytest.raises(ValueError, match="grid_lean_margin"):
        models_hub.rules()
    monkeypatch.setattr(cfg, "_read", lambda name: {**full, "grid_lean_margin": 0})
    assert models_hub.rules()["grid_lean_margin"] == 0
    monkeypatch.setattr(cfg, "_read", lambda name: {**full, "grid_lean_margin": -1})
    with pytest.raises(ValueError, match="at least 0"):
        models_hub.rules()


def test_a_grid_cell_is_counts_and_a_state_and_never_the_score():
    """#787, decided 2026-12-17: the hub grid shows counts. The category score
    is Compare's only (rule 3), so it must not be in what this view returns."""
    from judge.config import board_ordering_z, category_scores, slug_parents

    cfg, parents, z = category_scores(), slug_parents(), board_ordering_z()
    section = "best_for"
    parent = cfg["categories"][0]["key"]
    heading = next(p for (s, p), k in cfg["parent_to_category"].items()
                   if s == section and k == parent)

    def rows(pos, neg, both=0, neutral=0):
        out, n = [], 0
        for count, pols in ((pos, ["positive"]), (neg, ["negative"]),
                            (both, ["positive", "negative"]), (neutral, ["neutral"])):
            for _ in range(count):
                n += 1
                out += [(section, "any-slug", heading, f"d{n}", p) for p in pols]
        return out

    def first(r, margin=0):
        return models_hub.grid_cells(r, cfg, parents, z, margin=margin)[0]

    floor = cfg["min_sided_reports"]
    assert first(rows(floor + 2, 1))["state"] == "leans_working"
    assert first(rows(1, floor + 2))["state"] == "leans_problems"
    assert first(rows(floor, floor))["state"] == "mixed"
    # A cell leans only when the counts differ by MORE than the margin
    # (grid_lean_margin; #796 review, 2026-12-17).
    assert first(rows(floor + 1, floor), margin=1)["state"] == "mixed"
    assert first(rows(floor, floor + 1), margin=1)["state"] == "mixed"
    assert first(rows(floor + 2, floor), margin=1)["state"] == "leans_working"
    assert first(rows(floor, floor + 2), margin=1)["state"] == "leans_problems"
    assert first(rows(floor + 1, floor), margin=0)["state"] == "leans_working"
    # Below Compare's own floor a cell leans neither way (rule 6).
    assert first(rows(floor - 1, 0))["state"] == "too_few"
    assert first(rows(0, 0, neutral=4))["state"] == "too_few"
    # No report is its own state, never a zero-count lean (rule 4).
    assert first([])["state"] == "none"
    cell = first(rows(floor + 2, 1, both=1, neutral=2))
    assert cell["split"] == {"positive": floor + 3, "negative": 2, "neutral": 2, "both": 1}
    assert cell["reports"] == floor + 6   # positive + negative - both + neutral
    assert set(cell) == {"key", "state", "reports", "split"}
    assert cell["state"] in models_hub.GRID_STATES
    for c in models_hub.grid_cells(rows(9, 1), cfg, parents, z, margin=1):
        assert "score" not in c and "sided" not in c


def test_the_grid_lists_the_most_reported_models_and_counts_a_report_once():
    from judge.config import category_scores

    cfg = category_scores()
    one_per_category = {k: (s, p) for (s, p), k in cfg["parent_to_category"].items()
                        if s in cfg["scored_sections"]}
    (s1, h1), (s2, h2) = list(one_per_category.values())[:2]   # two different categories

    class Conn:
        def execute(self, sql, params=()):
            self._names = "FROM model_version WHERE" in sql
            return self

        def fetchall(self):
            if self._names:
                return [("p/big", "Provider: Big")]
            return ([("p/big", s1, "x", h1, f"d{i}", "positive") for i in range(5)]
                    # d0 is filed under a second category too: still one report.
                    + [("p/big", s2, "y", h2, "d0", "negative")]
                    + [("p/small", s1, "x", h1, "e1", "positive")]
                    # Filed under no category: the model has no row.
                    + [("p/none", "best_for", "x", "no-such-heading", "f1", "positive")])

    out = models_hub.grid_view(Conn(), {"grid_models": 1, "grid_lean_margin": 1})
    assert out["lean_margin"] == 1
    assert [m["id"] for m in out["models"]] == ["p/big"]      # cut at 1, most reports first
    assert out["models"][0]["reports"] == 5 and out["models"][0]["label"] == "Provider: Big"
    assert out["models_with_reports"] == 2                     # p/none is not counted
    assert [c["key"] for c in out["models"][0]["cells"]] == [c["key"] for c in out["categories"]]
    assert out["min_sided_reports"] == cfg["min_sided_reports"]


def test_a_benchmark_section_must_name_a_real_section_and_a_real_category(monkeypatch):
    """Rule 12: a misspelt section or category would match nothing and read as
    "no category for this benchmark", so it fails at load instead."""
    import judge.config as cfg

    real = cfg._read
    assert models_hub.benchmark_sections()                      # the contract as committed loads

    def with_map(mapping):
        def read(name):
            return {"benchmark_sections": mapping} if name == "models_hub.yaml" else real(name)
        monkeypatch.setattr(cfg, "_read", read)

    with_map({"codng": "coding"})
    with pytest.raises(ValueError, match="not a section"):
        models_hub.benchmark_sections()
    with_map({"coding": "codng"})
    with pytest.raises(ValueError, match="not a category"):
        models_hub.benchmark_sections()
    with_map({})
    with pytest.raises(ValueError, match="missing or empty"):
        models_hub.benchmark_sections()


def test_reports_beside_a_benchmark_keep_three_absences_apart_and_carry_no_score():
    """#787, decided 2026-12-17 (option A): counts beside a score, no new figure.
    A section with no category, a model the registry does not hold and a
    registry model nobody reported on are three different things."""
    from judge.config import category_scores

    cfg = category_scores()
    cat = cfg["categories"][0]["key"]
    section, heading = next((s, p) for (s, p), k in cfg["parent_to_category"].items()
                            if k == cat and s in cfg["scored_sections"])
    axes = [
        {"key": "bench_a", "section_key": "sec_a",
         "values": [{"id": "p/reported"}, {"id": "p/silent"}, {"id": "p/unknown"}]},
        {"key": "bench_b", "section_key": "sec_unmatched", "values": [{"id": "p/elsewhere"}]},
    ]
    asked = {}

    class Conn:
        def execute(self, sql, params=()):
            self._names = "FROM model_version WHERE" in sql
            asked.setdefault("ids", params[0])
            return self

        def fetchall(self):
            if self._names:
                return [("p/reported",), ("p/silent",)]
            return [("p/reported", section, "x", heading, f"d{i}", "positive") for i in range(4)]

    out = models_hub.beside_view(Conn(), axes, {"sec_a": cat}, margin=1)
    assert out["lean_margin"] == 1
    assert out["by_axis"] == {"bench_a": cat, "bench_b": None}
    assert list(out["categories"]) == [cat] and list(out["cells"]) == [cat]
    # A model on an unmatched benchmark only is never looked up.
    assert asked["ids"] == ["p/reported", "p/silent", "p/unknown"]
    cells = out["cells"][cat]
    assert cells["p/reported"]["state"] == "leans_working" and cells["p/reported"]["reports"] == 4
    assert cells["p/silent"] == {"state": "none", "reports": 0,
                                 "split": {"positive": 0, "negative": 0, "neutral": 0, "both": 0}}
    assert "p/unknown" not in cells                              # not in the registry: no cell
    assert all(set(c) == {"state", "reports", "split"} for c in cells.values())
    assert "score" not in str(out) and "sided" not in str(out["cells"])
    assert out["min_sided_reports"] == cfg["min_sided_reports"]


def test_jobs_keep_the_board_order_and_are_cut_never_reranked():
    r = {"jobs_max": 2, "models_per_job": 2, "job_min_voices": 10}
    reports = {"newest_report": "2026-11-29", "axes": [
        # The board's order inside a job is kept even where a later model has
        # more voices: the order is the board's, not a count's.
        {"kind": "job", "slug": "coding", "name": "Coding", "voices": 50, "reports": 60,
         "models": [_model("a", 3), _model("b", 30), _model("c", 1, "neutral")]},
        {"kind": "job", "slug": "chat", "name": "Chat", "voices": 9, "reports": 9, "models": []},
        {"kind": "capability", "slug": "x", "name": "X", "voices": 99, "reports": 99, "models": []},
        {"kind": "job", "slug": "agents", "name": "Agents", "voices": 80, "reports": 90,
         "models": [_model("d", 2)]},
    ]}
    out = models_hub.jobs_view(reports, r)
    assert [j["slug"] for j in out["jobs"]] == ["agents", "coding"]  # most voices first; chat < 10
    coding = out["jobs"][1]
    assert [m["id"] for m in coding["models"]] == ["p/a", "p/b"]       # cut at 2, order kept
    assert coding["models_total"] == 3
    assert set(coding["models"][0]) == {"id", "label", "voices", "reports", "split", "group"}
    assert out["jobs_listed"] == 2


def test_the_scatter_takes_only_charted_values_one_per_model_and_computes_nothing(monkeypatch):
    def v(key, percent, chart=True, display=None):
        return {"key": key, "label": key.upper(), "section": "coding", "section_label": "Coding",
                "better": "higher",
                "order": 1, "chart": chart, "percent": percent, "display": display or str(percent),
                "source_label": "Src", "url": "https://src.example", "source_date": None,
                "collected_at": "2026-11-27"}
    built = {"updated_at": "t", "withheld_for_review": 0, "models": [
        {"id": "p/a", "label": "A", "series": [
            {"values": [v("swe", 70.5), v("swe_rank", None, chart=False)]},
            {"values": [v("swe", 99.0)]}]},              # a second series: not a second point
        {"id": "p/b", "label": "B", "series": [{"values": [v("swe", 60.0), v("ioi", 40.0)]}]},
    ]}
    monkeypatch.setattr(benchmarks, "_charts_kept", benchmarks._Kept(("k",), built, 0.0))
    out = benchmarks.chart_axes()
    swe = next(a for a in out["axes"] if a["key"] == "swe")
    assert [(x["id"], x["percent"]) for x in swe["values"]] == [("p/a", 70.5), ("p/b", 60.0)]
    assert swe["section_key"] == "coding"     # read by models_hub.beside_view
    assert {a["key"] for a in out["axes"]} == {"swe", "ioi"}    # the rank card is not charted
    assert out["axes"][0]["key"] == "swe"                        # most models first


def test_no_kept_charts_is_none_not_an_empty_list(monkeypatch):
    monkeypatch.setattr(benchmarks, "_charts_kept", None)
    assert benchmarks.chart_axes() is None


def test_the_hub_warmer_asks_each_route_each_round_and_survives_a_failure(monkeypatch):
    """#796 review, 2026-12-17: the grid and the reports beside a benchmark are
    asked for at startup and again every half of MAX_AGE_SECONDS, so the cache
    rebuilds them before a visitor meets a build. A failing route only logs.
    The map (site review phase 6 part E) is the third route."""
    import threading

    from judge import app as app_module
    from judge.industry_ai import cache

    asked, slept = [], []

    def grid():
        asked.append("grid")
        raise RuntimeError("database away")

    monkeypatch.setattr(app_module, "models_hub_grid", grid)
    monkeypatch.setattr(app_module, "models_hub_benchmark_reports",
                        lambda: asked.append("beside"))
    monkeypatch.setattr(app_module, "models_hub_map", lambda: asked.append("map"))
    app_module._warm_models_hub(rounds=2, sleep=slept.append)
    for t in threading.enumerate():
        if t.name == "models-hub-warm":
            t.join(timeout=10)
    assert asked == ["grid", "beside", "map"] * 2           # the failure did not stop it
    assert slept == [cache.MAX_AGE_SECONDS // 2]            # between rounds, not after
    assert cache.MAX_AGE_SECONDS // 2 > cache.TTL_SECONDS   # each ask starts a rebuild
