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
            "changelog_max", "scatter_min_values", "feed_models_max", "feed_items")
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
