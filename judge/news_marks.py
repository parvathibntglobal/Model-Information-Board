"""News marks on a model's weekly line (site review phase 6, part D; #798).

A mark says: in this week, a News story began whose HEADLINE TITLE names this
model. The rule is the one measured before anything was drawn
(docs/measurements/news-marks-model-list-check-2026-12-21.md): over all 159
story-model pairs of the 30-day stories on 2026-12-21, a model named in some
headline's title was the story's subject in 59 of 62 pairs, and a model named
only in a brief in 16 of 97. So a story whose model appears only in a brief
gets no mark. That split was found on the same pairs it was measured on, so it
is re-checked on stories it was not chosen from before this is relied on
(rule 8); the page words a mark as what code checks ("a headline names this
model"), never as "news about it".

The stories are `news_stories.full_view`'s, the same grouping and window a
story page opens (`max_days`), so every mark links to a story page that
exists. Weeks older than that window can carry no mark, and the page says so
(rule 4: no mark there is not "no news").

Counts only: no score, no weight. A pair is marked only when the model is in
the story's own model list (`max_models` cap included), as measured.
"""
from __future__ import annotations

from typing import Any

from judge import news


def title_named(story: dict[str, Any], names, pattern) -> dict[str, dict[str, Any]]:
    """Each model any of the story's headline TITLES names, with the first
    headline that names it, by the same matcher and name table the story's own
    model list came from."""
    out: dict[str, dict[str, Any]] = {}
    for h in story["headlines"]:
        for m in news.mentioned_models(h["title"], names, len(names), pattern, trace=False):
            out.setdefault(m, h)
    return out


def marks_by_model(view: dict[str, Any], names, pattern) -> dict[str, list[dict[str, Any]]]:
    """Each model's marked stories, oldest first. Only a model in the story's
    list AND named in a headline title is marked. A mark carries the headline
    that names the model, which need not be the story's lead (a newsletter
    line naming three releases can join a story about one of them)."""
    out: dict[str, list[dict[str, Any]]] = {}
    for st in view["stories"]:
        listed = [m["id"] for m in st["models"]]
        if not listed:
            continue
        named = title_named(st, names, pattern)
        for mid in listed:
            if mid in named:
                h = named[mid]
                out.setdefault(mid, []).append({
                    "key": st["key"], "title": st["title"],
                    "headline": h["title"], "headline_source": h["source_label"],
                    "first_at": st["first_at"],
                    # An undated lead is placed by when we first saw it; the
                    # story page says so, and so does the mark (rule 6).
                    "undated": bool(st.get("lead_undated")), "sources": st["sources"],
                })
    for marks in out.values():
        marks.sort(key=lambda m: m["first_at"] or "")
    return out


def for_model(model_id: str, built: dict[str, Any]) -> dict[str, Any]:
    """One model's marks from `build`'s result: the window they cover is always
    stated, so an empty list reads as "none in these days", never "none"."""
    return {"model": model_id, "since": built["since"], "days": built["days"],
            "marks": built["by_model"].get(model_id, [])}


def build(view: dict[str, Any], names, pattern) -> dict[str, Any]:
    """Every model's marks over one 30-day view, kept as one answer."""
    return {"since": view["since"], "days": view["days"],
            "by_model": marks_by_model(view, names, pattern)}
