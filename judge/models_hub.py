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
    # Zero is a real margin (any difference leans), so it is checked apart.
    try:
        out["grid_lean_margin"] = int(raw["grid_lean_margin"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"contract/models_hub.yaml: missing or non-integer {exc}") from exc
    if out["grid_lean_margin"] < 0:
        raise ValueError("contract/models_hub.yaml: grid_lean_margin must be at least 0")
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


def grid_cells(rows, cfg: dict, leaf_parent: dict, z: float, *, margin: int) -> list[dict]:
    """One model's eight category cells, WITHOUT the score.

    A cell leans only when its working and problem counts differ by MORE than
    `margin` (contract/models_hub.yaml `grid_lean_margin`, passed in, no
    default: rule 12); otherwise it is `mixed`. On #796 (2026-12-17) a cell
    leaned on a one-report difference, which the page then drew as a lean.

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
        elif c["positive"] - c["negative"] > margin:
            state = "leans_working"
        elif c["negative"] - c["positive"] > margin:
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
                           "cells": grid_cells(rows, cfg, leaf_parent, z,
                                               margin=r["grid_lean_margin"])})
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
        "lean_margin": r["grid_lean_margin"],  # read by CategoryGrid.jsx's key
        "rules": r,
    }


def benchmark_sections() -> dict[str, str]:
    """contract/models_hub.yaml `benchmark_sections`: a benchmark section ->
    the category whose reports are shown beside its benchmarks. A section left
    out has no category, and the page says so in words (rule 4).

    A name that is not a real section or a real category fails here (rule 12):
    a misspelt one would otherwise match nothing and read as "no category"."""
    from judge.config import _read, category_scores

    got = (_read("models_hub.yaml") or {}).get("benchmark_sections")
    if not isinstance(got, dict) or not got:
        raise ValueError("contract/models_hub.yaml: benchmark_sections is missing or empty")
    sections = {c["key"] for c in (_read("benchmarks/benchmarks.yaml") or {}).get("categories", [])}
    cats = {c["key"] for c in category_scores()["categories"]}
    for section, cat in got.items():
        if section not in sections:
            raise ValueError(f"contract/models_hub.yaml: benchmark_sections names {section!r}, "
                             "which is not a section of contract/benchmarks/benchmarks.yaml")
        if cat not in cats:
            raise ValueError(f"contract/models_hub.yaml: benchmark_sections sends {section!r} to "
                             f"{cat!r}, which is not a category of contract/category_scores.yaml")
    return {str(k): str(v) for k, v in got.items()}


def beside_view(conn, axes: list[dict], sections: dict[str, str], *,
                margin: int) -> dict[str, Any]:
    """Reports beside a benchmark (decided on #787, 2026-12-17: one benchmark
    at a time, its score as printed, the matching category's bar and counts
    beside it, and no new figure).

    This sends only the reports side; the scores are `/ai-benchmarks/axes`'
    own, as printed, and the page puts the two in one row. For every model on a
    charted benchmark whose section has a category: that category's cell, as
    `grid_cells` counts it - so NO SCORE, no share and no agreement figure
    (rule 3). Nothing here says whether a benchmark and the reports agree.

    THREE ABSENCES, KEPT APART (rules 4 and 6):
      a section with no category    `by_axis[key]` is None
      a model not in the registry   it has no entry under `cells[category]`
      a registry model, no reports  a cell with state `none`
    """
    from judge import publication
    from judge.config import board_ordering_z, category_scores, slug_parents

    cfg, leaf_parent, z = category_scores(), slug_parents(), board_ordering_z()
    by_axis = {a["key"]: sections.get(a["section_key"]) for a in axes}
    wanted = [c for c in cfg["categories"] if c["key"] in set(by_axis.values())]
    ids = sorted({v["id"] for a in axes if by_axis[a["key"]] for v in a["values"]})
    cells: dict[str, dict[str, dict]] = {c["key"]: {} for c in wanted}
    if ids and wanted:
        known = [r[0] for r in conn.execute(
            "SELECT DISTINCT canonical_id FROM model_version WHERE canonical_id = ANY(%s)",
            (ids,)).fetchall()]
        pub_sql, pub_args = publication.sql_counted_document("board_entry.document_id")
        by_model: dict[str, list] = {}
        for cid, *row in conn.execute(
                _GRID_SQL + "AND COALESCE(mv.canonical_id, board_entry.model_version_id) = ANY(%s) "
                + pub_sql, (known, *pub_args)).fetchall():
            by_model.setdefault(cid, []).append(row)
        for cid in known:
            for c in grid_cells(by_model.get(cid, []), cfg, leaf_parent, z, margin=margin):
                if c["key"] in cells:
                    cells[c["key"]][cid] = {k: c[k] for k in ("state", "reports", "split")}
    return {
        "categories": {c["key"]: c["name"] for c in wanted},
        "by_axis": by_axis,
        "cells": cells,
        "min_sided_reports": cfg["min_sided_reports"],
        "lean_margin": margin,  # read by BesideReports.jsx's key
    }


#: The registry's release dates (site review phase 5, part C; decided on #798).
RELEASES_SQL = """
SELECT canonical_id, display_name, release_date, provenance FROM model_version
ORDER BY release_date DESC NULLS LAST, display_name, canonical_id"""


def releases_view(conn) -> dict[str, Any]:
    """Every registry model with a release date, newest first, and every one
    without, named (site review phase 5, part C; decided on #798).

    WHAT THE DATE IS. For a polled model it is OpenRouter's `created` date
    (collect/registry/openrouter.py), the day OpenRouter listed it, which can be
    later than the maker's announcement; the page says so. A hand-entered
    (`unpolled`) model has no OpenRouter listing and so no date: it is counted
    and named under the strip and never placed at a guessed date (rule 6).
    On 2026-12-21 all 350 polled models had a date and none of the 47 unpolled
    did (shared database, read-only).

    A `~` ROUTING POINTER is kept out of the strip and named with its reason:
    its date is when the pointer last moved, not when anything launched
    (collect/cli.py says the same). There were none on 2026-12-21.
    """
    dated: list[dict[str, Any]] = []
    undated: list[dict[str, Any]] = []
    pointers: list[dict[str, Any]] = []
    rows = conn.execute(RELEASES_SQL).fetchall()
    for cid, name, released, provenance in rows:
        item = {"id": cid, "name": name or cid}
        if cid.startswith("~"):
            pointers.append(item)
        elif released is None:
            undated.append({**item, "hand_entered": provenance == "unpolled"})
        else:
            dated.append({**item, "release_date": released.isoformat()})
    return {"registry_models": len(rows), "dated": dated, "undated": undated,
            "pointers": pointers}
