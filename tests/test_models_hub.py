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
    monkeypatch.setattr(cfg, "_read", lambda name: {"panel_max": 5})
    with pytest.raises(ValueError, match="models_hub.yaml"):
        models_hub.rules()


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
        return {"key": key, "label": key.upper(), "section_label": "Coding", "better": "higher",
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
    assert {a["key"] for a in out["axes"]} == {"swe", "ioi"}    # the rank card is not charted
    assert out["axes"][0]["key"] == "swe"                        # most models first


def test_no_kept_charts_is_none_not_an_empty_list(monkeypatch):
    monkeypatch.setattr(benchmarks, "_charts_kept", None)
    assert benchmarks.chart_axes() is None
