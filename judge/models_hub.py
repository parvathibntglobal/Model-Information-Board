"""The Models hub (/ai-models): where the Models, Tools and Insights menus meet.
2026-11-30, anooj (feat/data-representation).

Arranged the way Artificial Analysis arranges model data, within our rules:
the page reads the catalogue, the benchmarks and the updates it already had,
and this module adds the one thing the page cannot cut cheaply from them - each
job's leading models, from the Reports page's own view.

NOTHING IS SCORED HERE (rule 3). A job's models come in the board's order
(judge/reports.py: groups, then a Wilson lower bound the board never emits),
with their counts; no number is added to them.
"""

from __future__ import annotations

from typing import Any


def rules() -> dict[str, int]:
    """contract/models_hub.yaml, validated. Every key required (rule 12)."""
    from judge.config import _read

    raw = _read("models_hub.yaml") or {}
    keys = ("panel_max", "panel_min_voices", "jobs_max", "models_per_job", "job_min_voices",
            "changelog_max", "scatter_min_values", "feed_items", "grid_models")
    try:
        out = {k: int(raw[k]) for k in keys}
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"contract/models_hub.yaml: missing or non-integer {exc}") from exc
    if min(out.values()) < 1:
        raise ValueError("contract/models_hub.yaml: every number must be at least 1")
    return out


def jobs_view(reports: dict[str, Any], r: dict[str, int]) -> dict[str, Any]:
    """The jobs (best-for) with the most voices, each with its first
    `models_per_job` models in the board's order. From `reports_view`'s output,
    unchanged but cut: same counts, same order, same groups."""
    jobs = [a for a in reports.get("axes", [])
            if a.get("kind") == "job" and a.get("voices", 0) >= r["job_min_voices"]]
    jobs.sort(key=lambda a: (-a["voices"], a["name"]))
    out = []
    for a in jobs[: r["jobs_max"]]:
        out.append({
            "slug": a["slug"], "name": a["name"], "voices": a["voices"],
            "reports": a["reports"], "models_total": len(a["models"]),
            "models": [{"id": m.get("canonical") or m["key"], "label": m["label"],
                        "voices": m["voices"], "reports": m["reports"],
                        "split": m["split"], "group": m["group"]}
                       for m in a["models"][: r["models_per_job"]]],
        })
    return {"jobs": out, "jobs_listed": len(jobs), "newest_report": reports.get("newest_report"),
            "rules": r}


#: A cell's five states, from counts only. `leans_*` compares two counts the
#: cell shows; it is not a score and carries no number of its own (rule 3).
GRID_STATES = ("none", "too_few", "leans_working", "leans_problems", "mixed")

_GRID_SQL = """
SELECT COALESCE(mv.canonical_id, board_entry.model_version_id), board_entry.section,
       COALESCE(board_entry.ruling_target, board_entry.slug), board_entry.parent_proposed,
       board_entry.document_id, board_entry.polarity
FROM board_entry LEFT JOIN model_version mv ON mv.id = board_entry.model_version_id
WHERE board_entry.ruling IS DISTINCT FROM 'declined' """


def grid_cells(rows, cfg: dict, leaf_parent: dict, z: float) -> list[dict]:
    """One model's eight category cells, WITHOUT the score.

    The counts are `category_scores.score_categories`' own, so a cell here and
    the same category on Compare count the same reports. The score and its
    `sided` figure are dropped before anything leaves this function: rule 3's
    second exception allows the score on Compare only (decided for this grid on
    #787, 2026-12-17), and a score in a payload is one render from a page.

    `too_few` is Compare's own floor (`min_sided_reports`): below it the cell
    says so and leans neither way (rule 6)."""
    from judge import category_scores

    out = []
    for c in category_scores.score_categories(rows, cfg, leaf_parent, z):
        if c["state"] in ("none", "too_few"):
            state = c["state"]
        elif c["positive"] > c["negative"]:
            state = "leans_working"
        elif c["negative"] > c["positive"]:
            state = "leans_problems"
        else:
            state = "mixed"
        out.append({"key": c["key"], "state": state, "reports": c["reports"],
                    "split": {k: c[k] for k in ("positive", "negative", "neutral", "both")}})
    return out


def grid_view(conn, r: dict[str, int]) -> dict[str, Any]:
    """The hub's category grid: the `grid_models` models with the most reports
    filed under any category, most reports first (an order by a count each row
    shows), each with its eight cells. Counted documents only, as on Compare."""
    from judge import category_scores as scores
    from judge import publication
    from judge.config import board_ordering_z, category_scores, slug_parents

    cfg, leaf_parent, z = category_scores(), slug_parents(), board_ordering_z()
    file = scores.filer(cfg, leaf_parent)
    pub_sql, pub_args = publication.sql_counted_document("board_entry.document_id")
    by_model: dict[str, list] = {}
    for cid, *row in conn.execute(_GRID_SQL + pub_sql, pub_args).fetchall():
        by_model.setdefault(cid, []).append(row)
    models = []
    for cid, rows in by_model.items():
        # A report filed under two categories is one report in the row's total.
        filed = {doc for section, slug, proposed, doc, _pol in rows
                 if file(section, slug, proposed) is not None}
        if filed:
            models.append({"id": cid, "reports": len(filed),
                           "cells": grid_cells(rows, cfg, leaf_parent, z)})
    models.sort(key=lambda m: (-m["reports"], m["id"]))
    shown = models[: r["grid_models"]]
    names = dict(conn.execute(
        "SELECT canonical_id, display_name FROM model_version WHERE canonical_id = ANY(%s)",
        ([m["id"] for m in shown],)).fetchall()) if shown else {}
    for m in shown:
        m["label"] = names.get(m["id"]) or m["id"]
    return {
        "categories": [{"key": c["key"], "name": c["name"]} for c in cfg["categories"]],
        "models": shown,
        "models_with_reports": len(models),
        "min_sided_reports": cfg["min_sided_reports"],
        "rules": r,
    }
