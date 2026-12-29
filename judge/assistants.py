"""The AI assistants page (PROPOSED, 2026-11-12): the registry's personal agents
and coding builders, grouped by `contract/assistant_groups.yaml`, with what
people report about each COUNTED, and on an assistant's own page the
reports behind its jobs and problems shown under the publication rules.

NOTHING NEW IS COUNTED HERE. Every figure comes from a function the board
already uses, so this page cannot disagree with it:

    evidence_for_model   a model's jobs and capabilities, its distinct voices
                         (people) and distinct documents (reports); `declined`
                         rulings excluded, `merged` rows under their target
    reports_view         per job / capability / metric, each model's voices,
                         reports and positive / negative / neutral split
    issues_for           capabilities with problems from at least N people
    board_freshness      when the board last changed for a model

ALWAYS THE PUBLIC VIEW. Totals count every source
(`publication.hidden_from_counts`), as `/reports` does. The list endpoint is
counts only. The DETAIL endpoint also carries, under each job and problem, the
reports behind its counts, by `_treatment` (contract/publication.yaml
`assistants_page`, agreed 2026-11-12; citations through the feed's `cite_source`):

    embed-only source (reddit, x)   NO text, no link, no handle: the ids the
                                    platform's official embed needs, loaded by
                                    the reader's click (`cite_source`)
    withheld source (arxiv, bluesky, no recorded source), or held
                                    nothing at all - counted in `omitted`
    any other source                the verified quote, its platform name and
                                    an https link to the source; with no such
                                    link, nothing - counted in `unlinked`

No document id, author or handle leaves this module. A paraphrase is not
available (the feed's paraphraser runs for seated models and costs money).

NO SCORE, NO RANK (rule 3). A card carries counts. The members of a group keep
the order of the contract file, which is not a ranking, and a comparison cell is
three counts of REPORTS (working / neutral / problems): a document is "working"
when it has a positive statement about the model on that job or capability, and
may be both. The people counts are per card and per issue, where the board
counts people; the comparison table is in reports because that is the unit the
board's split is held in.

ABSENCE IS NOT A VERDICT (rules 4 and 6). An assistant with no reports is one
of three states, because they are different absences (2026-11-17; the third
from the #634 review, 2026-11-18):

    no_reports       the agent fetch has COMPLETED a search for it and nobody
                     has reported on it: an absence we looked for
    search_starting  listed in contract/tracked_agents.yaml with the run
                     switched on, and no completed fetch yet: nothing counted,
                     and not because nobody talks about it
    not_tracked      nothing searches for it (not listed, or the agent run is
                     switched off), so nothing has been counted: a gap in
                     coverage. 23 of the 31 "works for you" members were this
                     on 2026-11-17 and read as "No reports yet", i.e. as if
                     nobody talked about them

All three are distinct from one with problems reported. An assistant that is not
tracked but has reports (found by another fetch) is `reports`: counts are
counts wherever they came from. A member of the grouping file the registry
does not hold is COUNTED (`not_in_registry`) rather than dropped or rendered
empty.
"""

from __future__ import annotations

from datetime import UTC, datetime

from judge import publication
from judge.config import (
    agent_canonical_ids,
    agent_run_rule,
    assistant_groups,
    board_vocabulary,
    tracked_agents,
)


def _fetch_state(conn) -> tuple[tuple[set[str], set[str]], dict]:
    """((listed, searched), agent_fetch).

    `listed` and `searched` are the canonical ids the agent fetch is set to
    search for, and the registry row ids it HAS searched.

    LISTED IS NOT SEARCHED (#634 review, Parvathi, 2026-11-18). Being in
    contract/tracked_agents.yaml says a fetch will run, not that one has: a
    newly listed agent can wait a night or more for its turn (group turns, the
    run's time and spend ceilings). So `searched` is the scheduler's own test,
    `due_rows` and its LAST_SUCCESS: an `end` record with status ok that read
    something or could have. With `run.enabled: false` nothing searches, so
    both sets are empty and every silent assistant is `not_tracked`.

    `agent_fetch` IS WHEN THE AGENTS WERE LAST FETCHED (#669 review, Parvathi,
    2026-11-25). Since #669 the agent fetch has no schedule and runs only when
    someone starts it, so a page that has stopped getting reports would read as a
    quiet one (rule 4). It comes from those same LAST_SUCCESS times, so it can
    never disagree with a card's state. Three states, each said in words on the
    page, never shown as a date or as "never":
        off    `run.enabled: false` - nothing is fetched
        never  switched on, and no fetch has completed for any agent
        ran    `last_at`, the newest completed fetch, and `oldest_at`, the
               oldest LAST completed fetch among the agents that have one (ISO
               times, UTC), over `fetched` of `tracked` agents

    THE NEWEST DATE IS NOT EVERY AGENT'S DATE (#674 review, Parvathi,
    2026-11-25). A run can cover some agents only (its "at most this many"
    input, its caps), so the newest date alone would make an agent searched
    weeks ago read as searched yesterday. `fetched`, `tracked` and `oldest_at`
    travel with it so the page names the population (rule 7). `tracked`
    counts every entry in contract/tracked_agents.yaml, a missing registry
    row included, because `due_rows` returns those rather than dropping them.
    """
    if not agent_run_rule().enabled:
        return (set(), set()), {"state": "off"}
    from scripts.run_scheduled_fetches import due_rows

    rows = due_rows(conn, "agents")
    listed = {a.registry for a in tracked_agents()}
    done = [r for r in rows if r.get("last_success") is not None]
    searched = {r["model_version_id"] for r in done}
    last_run = _last_run(conn, [r["model_version_id"] for r in rows if r.get("model_version_id")])
    extra = {"last_run": last_run} if last_run else {}
    if not done:
        return (listed, searched), {"state": "never", **extra}
    times = [r["last_success"] for r in done]
    return (listed, searched), {
        "state": "ran",
        "last_at": max(times).isoformat(),
        "oldest_at": min(times).isoformat(),
        "fetched": len(done),
        "tracked": len(rows),
        **extra,
    }


#: Each agent's newest ENDED run, however it ended. `due_rows` is not changed:
#: the scheduler goes on reading "due" from the last ok run.
_NEWEST_ENDED = """
    SELECT DISTINCT ON (r.model_version_id) r.run_id, e.at, e.payload->>'status'
      FROM fetch_log r
      JOIN fetch_log e ON e.run_id = r.run_id AND e.kind = 'end'
     WHERE r.kind = 'run' AND r.model_version_id = ANY(%s)
     ORDER BY r.model_version_id, e.at DESC
"""

_ERRORED_STAGES = """
    SELECT DISTINCT payload->>'name'
      FROM fetch_log
     WHERE kind = 'stage' AND run_id = ANY(%s) AND payload->>'status' = 'error'
"""


def _last_run(conn, mv_ids: list[str]) -> dict | None:
    """The agents' newest runs, whatever their ends (#784).

    `last_at` moves only on an `ok` end, so when one source fails in every run
    the page went on showing a date weeks old while documents were being read
    (found 2026-12-16: the X search failed for all 14 on two days, and the page
    said 24 Nov). That read as "nothing has been fetched", which was wrong
    (rule 4). So the page also gets: when the newest run ended, over how many
    agents have an ended run, how many of those newest runs did not end ok, and
    which stages errored in them, by the name the stage's own record carries
    ("Harvest · X" is sent as "X"). None when no run has ended."""
    if not mv_ids:
        return None
    ended = conn.execute(_NEWEST_ENDED, (mv_ids,)).fetchall()
    if not ended:
        return None
    not_ok = [run_id for run_id, _at, status in ended if status != "ok"]
    failed = sorted({(name or "").split("·")[-1].strip() or "a stage with no name"
                     for (name,) in conn.execute(_ERRORED_STAGES, (not_ok,)).fetchall()}
                    ) if not_ok else []
    return {
        "at": max(at for _run, at, _status in ended).isoformat(),
        "ended": len(ended),
        "not_ok": len(not_ok),
        "failed": failed,
    }


def _coverage(conn) -> tuple[set[str], set[str]]:
    """(listed, searched); see `_fetch_state`."""
    return _fetch_state(conn)[0]


def _state(reg: dict, reports: int, coverage: tuple[set[str], set[str]]) -> str:
    listed, searched = coverage
    if reports:
        return "reports"
    if reg["id"] in searched:
        return "no_reports"
    return "search_starting" if reg["canonical_id"] in listed else "not_tracked"

#: board section name by the kind the page uses
_SECTION_OF_KIND = {"job": "best_for", "capability": "capability"}
_TOP_JOBS = 3


def _registry(conn, canonical_ids: list[str]) -> dict[str, dict]:
    rows = conn.execute(
        "SELECT id, canonical_id, provider, display_name FROM model_version "
        "WHERE canonical_id = ANY(%s)",
        (canonical_ids,),
    ).fetchall()
    known = lambda p: None if (p or "").strip().lower() in ("", "unknown") else p  # noqa: E731
    names = _maker_names(conn, sorted({known(p) for _, _, p, _ in rows} - {None}))
    return {
        # NO MAKER IS SHOWN, NOT "unknown": a registry-only row whose maker is
        # not known carries provider 'unknown', which is a placeholder, not a
        # company (reviewer point, 2026-11-12). Absent stays absent (rule 6).
        cid: {"id": mid, "canonical_id": cid,
              "provider": known(provider),
              "provider_name": names.get(known(provider)),
              "display_name": name or cid}
        for mid, cid, provider, name in rows
    }


def _maker_names(conn, providers: list[str]) -> dict[str, str]:
    """{provider id: the maker's name as written}: `openai` -> `OpenAI`, spelled
    the way the catalogue spells it, from the prefix of the registry's own model
    names ("OpenAI: GPT-6 Sol"; judge/catalog.py `_provider_names`). A provider
    no model name carries a prefix for has no entry, and the page then shows no
    maker rather than the raw id ("meta", "xai") it printed until the writing
    handover of 2026-12-22."""
    if not providers:
        return {}
    from judge.catalog import _provider_names

    found = conn.execute(
        "SELECT provider, display_name FROM model_version "
        "WHERE provider = ANY(%s) AND display_name LIKE %s",
        (providers, "%:%"),
    ).fetchall()
    return _provider_names([{"provider": p, "name": n} for p, n in found])


def _vocab_names() -> dict[tuple[str, str], str]:
    out = {}
    for kind, section in _SECTION_OF_KIND.items():
        for items in (board_vocabulary().get(section) or {}).values():
            for it in items or []:
                out[(kind, it["slug"])] = it["name"]
    return out


def _axis_index(conn) -> dict[tuple[str, str, str], dict]:
    """{(kind, slug, canonical id): the model's counts on that axis}, from the
    Reports page's own view."""
    from judge.reports import reports_view

    index: dict[tuple[str, str, str], dict] = {}
    for axis in reports_view(conn)["axes"]:
        for m in axis["models"]:
            if m.get("canonical"):
                index[(axis["kind"], axis["slug"], m["canonical"])] = {
                    "name": axis["name"], **m}
    return index


def _documents(conn, doc_ids: set) -> tuple[int, str | None, dict]:
    """(platforms, newest report date, {document id: (source, posted_at)}) over
    a model's documents. The platform count names no platform and leaves out
    the withheld ones, as the Reports page does."""
    if not doc_ids:
        return 0, None, {}
    named = set(publication.withheld_sources())
    rows = conn.execute(
        "SELECT id, source, created_at FROM document WHERE id = ANY(%s)", (list(doc_ids),)
    ).fetchall()
    platforms = {s for _, s, _ in rows if s and s not in named}
    dates = [c for _, _, c in rows if c]
    return (len(platforms), (max(dates).date().isoformat() if dates else None),
            {d: (s, c) for d, s, c in rows})


def _treatment(source: str | None) -> str:
    """How a report from `source` may appear on this PUBLIC page, by
    contract/publication.yaml `assistants_page` (its own block, #625 review:
    the feed's rule is paraphrase-only, and this page quotes):

        omit    `held` (bluesky), or withheld from the public with no embed
                (arxiv, no recorded source): no text, no embed, no link -
                COUNTED by the caller
        embed   `embed_only` (reddit, x): the platform's official embed,
                never our copy of its text
        quote   every other source: the verified quote with its platform
                credit and an https link, or not shown at all (`_support`)
    """
    terms = publication.assistants_page_terms()
    if source in terms["held"]:
        return "omit"
    if source in terms["embed_only"]:
        return "embed"
    if publication.withheld_publicly(source):
        return "omit"
    return "quote"


def _support(conn, items: list[dict], info: dict, *, polarity: str | None = None) -> dict:
    """The reports behind one job's or problem's counts, for the public page:
    {"items": [...], "omitted": N, "unlinked": N, "total": N}. `total` counts
    every report (never truncated); `omitted` is how many came from a source we
    do not show publicly, and `unlinked` how many quotes have no https link to
    their source (rule 4: counted and said, never silently dropped). An item
    carries NO text for an embed-only source.

    ⚠ A QUOTE IS SHOWN ONLY WITH ITS LINK (#625 review, Parvathi). Its text
      without a link is the undertaking's second `voided_by` case ("a quote
      from any other source shown publicly without its platform credit and
      link"), so a quote whose cite has no `url` is counted in `unlinked` and
      its text never leaves this module."""
    from judge.feed.items import cite_source

    quotes = [q for it in items for q in it["quotes"]
              if polarity is None or q.get("polarity") == polarity]
    embed_docs = [q["document_id"] for q in quotes
                  if _treatment((info.get(q["document_id"]) or (None,))[0]) == "embed"]
    embeds = {}
    if embed_docs:
        embeds = {d: {"outcome": o, "url": u} for d, o, u in conn.execute(
            "SELECT document_id, outcome, url FROM feed_embed WHERE document_id = ANY(%s)",
            (embed_docs,)).fetchall()}
    epoch = datetime.min.replace(tzinfo=UTC)
    quotes.sort(key=lambda q: (info.get(q["document_id"]) or (None, None))[1] or epoch,
                reverse=True)
    out, omitted, unlinked, seen_embeds = [], 0, 0, set()
    for q in quotes:
        source, at = info.get(q["document_id"]) or (None, None)
        how = _treatment(source)
        if how == "omit":
            omitted += 1
            continue
        if how == "embed":
            if q["document_id"] in seen_embeds:
                continue
            seen_embeds.add(q["document_id"])
        cite = cite_source({"source": source, "url": q.get("url")},
                           embeds.get(q["document_id"]))
        if how == "quote" and not cite.get("url"):
            unlinked += 1
            continue
        out.append({"polarity": q.get("polarity"),
                    "posted_at": at.isoformat() if at else None,
                    "text": q["quote"] if how == "quote" else None,
                    "source": cite})
    return {"items": out, "omitted": omitted, "unlinked": unlinked, "total": len(quotes)}


def _evidence(conn, cid: str, hidden: list[str]) -> dict:
    """One assistant's counts: people, reports, platforms, newest, and the
    per-job / per-capability rows (people and reports; the split is added by
    the caller from the Reports page's index)."""
    from judge.store.board_entries import evidence_for_model

    ev = evidence_for_model(conn, cid, hidden=hidden, with_voices=True)
    docs = {q["document_id"] for sec in ("best_for", "capabilities", "metrics")
            for item in ev[sec] for q in item["quotes"] if q.get("document_id") is not None}
    platforms, newest, info = _documents(conn, docs)
    return {"ev": ev, "people": ev["voices"], "reports": len(docs),
            "platforms": platforms, "newest": newest, "info": info}


def _rows(items: list[dict], kind: str, cid: str, axes: dict, support=None) -> list[dict]:
    """`support(item)` adds the reports behind a row (detail page only)."""
    out = []
    for it in items:
        a = axes.get((kind, it["slug"], cid)) or {}
        split = a.get("split") or {}
        row = {
            # ONE NAME PER SLUG ON THE PAGE (slop audit, 2026-12-23): the
            # Reports page's axis name, the same for every assistant, before
            # this assistant's own item name - which follows its own reports,
            # so one card said "Agentic automation" and the next "Agentic
            # Automation" for the same job (rule 10: one name, two spellings).
            "slug": it["slug"], "name": a.get("name") or it.get("name") or it["slug"],
            "people": it["voices"], "reports": it["reports"],
            "working": int(split.get("positive", 0)),
            "neutral": int(split.get("neutral", 0)),
            "problems": int(split.get("negative", 0)),
        }
        if support is not None:
            row["evidence"] = support(it)
        out.append(row)
    out.sort(key=lambda r: (-r["people"], -r["reports"], r["slug"]))
    return out


def _tags(cid: str, cfg: dict) -> list[dict]:
    return [{"key": k, "label": cfg["tag_labels"][k]} for k in cfg["tags"].get(cid, [])]


def assistants_view(conn) -> dict:
    cfg = assistant_groups()
    hidden = list(publication.hidden_from_counts())
    in_group = {m for g in cfg["groups"] for m in g["members"]}
    registry = _registry(conn, sorted(in_group | set(agent_canonical_ids())))
    axes = _axis_index(conn)
    names = _vocab_names()
    coverage, agent_fetch = _fetch_state(conn)

    groups = []
    for g in cfg["groups"]:
        cards = []
        for cid in g["members"]:
            reg = registry.get(cid)
            if reg is None:
                continue
            e = _evidence(conn, cid, hidden)
            jobs = _rows(e["ev"]["best_for"], "job", cid, axes)
            cards.append({
                "id": reg["id"], "canonical_id": cid, "name": reg["display_name"],
                "provider": reg["provider"], "provider_name": reg["provider_name"],
                "tags": _tags(cid, cfg),
                "state": _state(reg, e["reports"], coverage),
                "people": e["people"], "reports": e["reports"], "newest": e["newest"],
                "top_jobs": [{k: j[k] for k in ("slug", "name", "people", "reports")}
                             for j in jobs[:_TOP_JOBS]],
            })
        compare = []
        for row in g["compare"]:
            cells = []
            # ONLY ASSISTANTS WITH REPORTS are columns of the table (reviewer
            # point B): a row of "No reports" per silent assistant is a wall.
            # They are listed, by name, under the cards (the page).
            for c in (c for c in cards if c["state"] == "reports"):
                a = axes.get((row["kind"], row["slug"], c["canonical_id"])) or {}
                split = a.get("split") or {}
                cells.append({
                    "canonical_id": c["canonical_id"],
                    "people": a.get("voices", 0), "reports": a.get("reports", 0),
                    "working": int(split.get("positive", 0)),
                    "neutral": int(split.get("neutral", 0)),
                    "problems": int(split.get("negative", 0)),
                })
            compare.append({"kind": row["kind"], "slug": row["slug"],
                            "name": names[(row["kind"], row["slug"])], "cells": cells})
        groups.append({
            "key": g["key"], "title": g["title"], "what": g["what"],
            "members": len(g["members"]),
            "not_in_registry": sum(1 for cid in g["members"] if cid not in registry),
            "assistants": cards, "compare": compare,
        })

    unclassified = [
        {k: registry[cid][k] for k in ("id", "canonical_id", "provider", "provider_name")}
        | {"name": registry[cid]["display_name"]}
        for cid in agent_canonical_ids() if cid in registry and cid not in in_group
    ]
    return {
        "groups": groups,
        "unclassified": unclassified,
        # Read by web/src/routes/Assistants.jsx `AgentFetchLine`.
        "agent_fetch": agent_fetch,
        "view": "public",
        "unit_note": (
            "Each person is counted once, however often they posted; a report is one "
            "post or article. In the comparison tables, each cell counts reports that "
            "say a job worked, was neutral, or had problems, and one report can say "
            "more than one. Counts, not a ranking."
        ),
    }


def assistant_detail(conn, ident: str) -> dict | None:
    """One assistant, or None when `ident` (canonical id or registry id) is not
    in the grouping file or the registry - the route answers 404."""
    from judge.blog_reference import issues_for
    from judge.freshness import board_freshness

    cfg = assistant_groups()
    row = conn.execute(
        "SELECT canonical_id FROM model_version WHERE id = %s OR canonical_id = %s",
        (ident, ident),
    ).fetchone()
    cid = row[0] if row else None
    group = next((g for g in cfg["groups"] if cid in g["members"]), None)
    if group is None:
        return None
    reg = _registry(conn, [cid])[cid]
    hidden = list(publication.hidden_from_counts())
    axes = _axis_index(conn)
    e = _evidence(conn, cid, hidden)
    info = e["info"]
    jobs = _rows(e["ev"]["best_for"], "job", cid, axes,
                 support=lambda it: _support(conn, [it], info))
    caps = _rows(e["ev"]["capabilities"], "capability", cid, axes)
    issues = issues_for(conn, cid)
    by_cap = {it["slug"]: it for it in e["ev"]["capabilities"]}
    problems = [
        {"slug": i["slug"], "name": i["name"], "people_with_problems": i["problems"],
         "people_it_works_for": i["working"], "latest": i["latest"],
         "evidence": _support(conn, [by_cap[i["slug"]]] if i["slug"] in by_cap else [],
                              info, polarity="negative")}
        for i in (issues or {"issues": []})["issues"]
    ]
    fresh = board_freshness(conn)["models"].get(cid) or {}
    return {
        "assistant": {"id": reg["id"], "canonical_id": cid, "name": reg["display_name"],
                      "provider": reg["provider"], "provider_name": reg["provider_name"]},
        "group": {"key": group["key"], "title": group["title"], "what": group["what"]},
        "tags": _tags(cid, cfg),
        "freshness": {"updated_at": fresh.get("updated_at"),
                      "newest_report_at": fresh.get("newest_report_at")},
        "state": _state(reg, e["reports"], _coverage(conn)),
        "evidence": {"people": e["people"], "reports": e["reports"],
                     "platforms": e["platforms"], "newest": e["newest"]},
        "best_for": jobs,
        "problems": problems,
        "problems_min_people": (issues or {}).get("min_engineers"),
        "capabilities": caps,
        # The publication rules, in the reader's words (contract/publication.yaml):
        # verified quotes with platform and link; Reddit/X only as the platform's
        # embed on click; withheld sources counted, never shown.
        "quotes_note": (
            "Under each job are the reports themselves: quotes linked to their source, "
            "Reddit and X posts as the platform's own embed (loaded when you click), and "
            "reports from sources we don't show publicly, counted but not shown."
        ),
        # Empty because nothing links a how-to post to an assistant yet; a reader
        # needs only the fact (the page shows this when the list is empty).
        "guides": [],
        "guides_note": "No how-to guides for this assistant yet.",
    }
