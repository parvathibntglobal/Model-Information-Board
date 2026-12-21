"""Which pages are worth indexing - SEO item 5 (proposed 2026-10-09).

One function, `indexable_pages`, answers it from the database and
`contract/indexing.yaml`. The frontend reads its answer through
`GET /seo/indexable` and marks every other page `noindex`; a sitemap
generator (SEO item 8) can read the same list, so the two cannot disagree.

NOTHING HERE MAKES THE SITE INDEXABLE. `web/index.html` carries
`noindex, nofollow` and a page can only make robots stricter. This decides
which pages stay out of search engines once that tag is lifted.

COUNTED ON THE PUBLIC VIEW, whatever view this server runs. A page's evidence
is what a public visitor would see, so withheld sources
(`contract/publication.yaml`) are not counted even on the team's internal
deployment - otherwise a page that looks substantial internally would be
indexed as a one-comment page publicly.

THE BOARD'S OWN COUNTING, NOT A SECOND ONE. Section pages and drill-downs are
counted by `board_sections` and model pages by `evidence_for_model` - the same
functions the pages render from - with the public withholding passed in. A
second count written here would be a second implementation that could drift
from what the page shows.

NO MODEL PARTICIPATES (rule 2). Thresholds live in the contract (rule 5) and a
missing one raises (rule 12).
"""

from __future__ import annotations

import itertools
from collections import Counter
from typing import Any
from urllib.parse import quote

#: board section key -> the URL segment the frontend routes on.
SEGMENT = {"best_for": "jobs", "capability": "capabilities", "metric": "metrics"}
PAGE_KINDS = ("section", "model_in_section", "model")


class IndexingContractError(RuntimeError):
    """`contract/indexing.yaml` is missing something this refuses to default."""


def rules() -> dict:
    """The contract, validated. Every key required; nothing defaulted."""
    from judge.config import _read

    raw = _read("indexing.yaml") or {}
    try:
        pages = raw["pages"]
        out = {
            "min_voices": {k: int(pages[k]["min_voices"]) for k in PAGE_KINDS},
            "always": [str(p) for p in raw["always"]],
            "never": [str(p) for p in raw["never"]],
            "blog_posts": str(raw["blog_posts"]),
            "model_type_min_models": int(raw["model_types"]["min_reported_models"]),
            "compare_min_voices": int(raw["compare_pairs"]["min_voices"]),
            "provider_alt_min_models": int(raw["provider_alternatives"]["min_models"]),
        }
    except (KeyError, TypeError, ValueError) as exc:
        raise IndexingContractError(
            f"contract/indexing.yaml is missing or malformed at {exc}. Every threshold "
            "is required; a defaulted one would index pages on a number nobody chose."
        ) from exc
    for kind, n in out["min_voices"].items():
        if n < 1:
            raise IndexingContractError(f"`pages.{kind}.min_voices` must be at least 1, not {n}.")
    if out["provider_alt_min_models"] < 1:
        raise IndexingContractError(
            "`provider_alternatives.min_models` must be at least 1, not "
            f"{out['provider_alt_min_models']}.")
    if out["compare_min_voices"] < 1:
        raise IndexingContractError(
            f"`compare_pairs.min_voices` must be at least 1, not {out['compare_min_voices']}.")
    if out["model_type_min_models"] < 1:
        raise IndexingContractError(
            "`model_types.min_reported_models` must be at least 1, not "
            f"{out['model_type_min_models']}.")
    if out["blog_posts"] != "approved_only":
        raise IndexingContractError(
            f"`blog_posts: {out['blog_posts']}` is not a known policy (only `approved_only`).")
    return out


def indexable_pages(conn: Any, *, reports_conn: Any = None) -> dict:
    """Every path worth indexing, with what admitted it, and per-kind tallies.

    Returns {"paths": [{"path", "kind", "voices", "about"}...], "tallies": {kind:
    {"pages", "indexable"}}, "rules": {...}}. `voices` is None for kinds with
    no evidence threshold. Paths are the canonical paths the frontend writes
    (web/src/seo/pages.js), so a page can test its own canonical against them.

    `about` (2026-12-01) names what the page shows - {"section", "slug"},
    {"model"}, {"provider"}, {"type"}, {"models": [a, b]} or {"slug"} - so the
    private sitemap (judge/internal_sitemap.py `_evidence_pages`) can
    fingerprint each page from its own data. `/seo/indexable` sends paths only.

    THE PUBLIC ADDRESSES (2026-10-20). The board's own pages (`/board/...`,
    `/models/...`) are signed-in since 2026-10-15 and noindex, so listing them
    told search engines about login walls while every public page fell to
    noindex - `noindexFor` keeps a page indexable only when its canonical is
    here. The same evidence now admits the public page that shows it:

        section           a job's /best-ai-model/:slug and a capability's
                          /best-ai-model/capability/:slug (the picker on it).
                          A metric is tallied and has no page of its own since
                          /reviews was removed (2026-12-01; #702 review)
        model             /ai-models/:canonical when the catalogue lists it, and
                          /alternatives/:name (the picker's alternatives to it);
                          /reviews/models/:canonical went with /reviews
        model_in_section  counted for the tally only - no public page shows one
                          model inside one section
        provider_alt      /alternatives/:provider (2026-10-22) - once the provider
                          has `provider_alternatives.min_models` models whose
                          own alternatives page is listed
        compare_pair      /compare/:a-vs-:b (2026-10-21) - two models that both
                          have `compare_pairs.min_voices` in one shared section
        glossary_term     /glossary/:slug - every term in glossary.yaml, which is
                          reviewed copy, so no evidence threshold applies
        model_type        /ai-models/:type (2026-10-21) - one type's list (image,
                          video...), once it shows enough models engineers
                          reported on; an empty type page is not invited
        assistant         /ai-assistants/:canonical (2026-12-17, PROPOSED with the
                          site review's phase 5) - an assistant in
                          contract/assistant_groups.yaml with `pages.model`
                          voices, counted on the public view like a model page
        analysis_report   /ai-news/reports/:slug (2026-12-17, PROPOSED) - every
                          approved Analysis report; a person approved each one,
                          so no evidence threshold applies. Read from
                          `reports_conn` when given (the reports' own database
                          while one is set; judge/app.py `_reports_conn`), else
                          `conn`

    NOT LISTED ON PURPOSE: a news story's page (/ai-news/:key). A story lives
    at most `stories.max_days` (contract/news_sources.yaml), so its address
    would leave search within a month; the News page itself is in `always`.
    """
    from judge import blog_store, publication
    from judge.store.board_entries import board_sections, voices_by_model

    r = rules()
    need = r["min_voices"]
    out: list[dict] = [{"path": p, "kind": "always", "voices": None} for p in r["always"]]
    tallies = {k: {"pages": 0, "indexable": 0} for k in PAGE_KINDS}

    # WHICH PAGES ARE WORTH INDEXING IS DECIDED BY WHAT THEY CAN SHOW. Totals on
    # a page count every source since 2026-10-15, but a page whose voices come
    # mostly from sources it may not quote is thin to a search engine - so the
    # threshold counts the quotable (public) voices only, as before.
    sections = board_sections(conn, hide_source=publication.withheld_publicly)
    # The catalogue, read once through its own view (only its modules name its
    # table): which models have an /ai-models page, which names two providers
    # share, and how many reported models each type shows.
    from judge.catalog import catalog_view

    catalogue = catalog_view(conn)
    listed = {m["id"] for m in catalogue.get("models") or []}
    registered = {c for (c,) in conn.execute(
        "SELECT canonical_id FROM model_version WHERE canonical_id IS NOT NULL").fetchall()}
    # COMPARISON PAIRS: in each section, the models with enough public voices.
    pairs: set[tuple[str, str]] = set()
    mkey_lastmod: dict[str, str] = {}
    # Models with a job or capability entry: what the picker can find
    # alternatives for (it reads no metrics - web/src/routes/ModelPicker.jsx).
    in_picker: set[str] = set()
    for key, seg in SEGMENT.items():
        for item in sections.get(key) or []:
            v = int(item.get("voices") or 0)
            tallies["section"]["pages"] += 1
            if v >= need["section"]:
                tallies["section"]["indexable"] += 1
                # LASTMOD: when the newest entry on the page was added, over the
                # same public rows the page shows. Absent rather than invented.
                # A JOB'S PUBLIC PAGE is the picker's /best-ai-model/<job>, the
                # same evidence asked as "which model" (2026-10-21); a
                # CAPABILITY'S is /best-ai-model/capability/<slug> (2026-12-01,
                # anooj on Parvathi's #702 review: they were indexed under
                # /reviews and keep a page). A metric's /reviews page went with
                # /reviews and has no successor to list.
                picker = {"jobs": "/best-ai-model/", "capabilities": "/best-ai-model/capability/"}
                if seg in picker:
                    out.append({"path": f"{picker[seg]}{item['slug']}", "kind": "section",
                                "voices": v, "lastmod": item.get("updated_at"),
                                "about": {"section": key, "slug": item["slug"]}})
            strong = sorted({
                m.get("model_canonical") for m in item.get("models") or []
                if int(m.get("voices") or 0) >= r["compare_min_voices"]
                and m.get("model_canonical") in listed and m.get("model_canonical") in registered})
            pairs.update(itertools.combinations(strong, 2))
            for m in item.get("models") or []:
                # THE READABLE ID IN THE ADDRESS (`anthropic/claude-opus-4.6`), the
                # same one the board links use; the internal key only as a fallback.
                mkey = m.get("model_canonical") or m.get("model_key") or m.get("model_version_id")
                if not mkey:
                    continue
                if key != "metric":
                    in_picker.add(mkey)
                mv = int(m.get("voices") or 0)
                # The model's newest entry across every section, for its own page.
                when = m.get("updated_at")
                if when and (mkey_lastmod.get(m.get("model_key")) or "") < when:
                    mkey_lastmod[m.get("model_key")] = when
                # Tallied, not listed: the drill-down lives only on the signed-in board.
                tallies["model_in_section"]["pages"] += 1
                if mv >= need["model_in_section"]:
                    tallies["model_in_section"]["indexable"] += 1

    # MODEL PAGES, by canonical id (SEO item 2: one URL per model). Only models
    # with any board entry can reach the threshold; the rest count as pages
    # with no evidence, so the tally's denominator is the whole registry.
    hidden = list(publication.withheld_sources())
    registry = conn.execute("SELECT id, canonical_id FROM model_version").fetchall()
    with_entries = {row[0] for row in conn.execute(
        "SELECT DISTINCT v.id FROM board_entry be JOIN model_version v "
        "  ON v.id = be.model_version_id OR v.canonical_id = be.model_version_id "
        "WHERE be.ruling IS DISTINCT FROM 'declined'").fetchall()}
    # A MODEL'S ALTERNATIVES PAGE is named by its own name (`gpt-6-astra`), or
    # `provider--model` when two registry models share that name - the rule the
    # picker writes its canonical by (web/src/routes/ModelPicker.jsx, altSlug).
    names = Counter(c.split("/", 1)[1] for _, c in registry if c and "/" in c)

    # Per provider, its models whose alternatives page is listed (below).
    with_alternatives: Counter = Counter()

    def alt_slug(canonical: str) -> str:
        name = canonical.split("/", 1)[1]
        return name if names[name] == 1 else canonical.replace("/", "--", 1)

    # A MODEL'S /ai-models PAGE EXISTS ONLY FOR WHAT THE CATALOGUE LISTS
    # (judge/catalog.py; anything else is a 404 there). A registry model with
    # reports but no listing had its /reviews page until 2026-12-01; now its
    # only listed page is its alternatives in the picker. `listed` is read above.

    # ONE QUERY FOR EVERY MODEL'S VOICES (#552, item 12). This asked
    # `evidence_for_model` once per model - two queries each - which was most of
    # the ~13 s the list took. `voices_by_model` applies the same gates and is
    # held equal to it, model by model, in tests/test_seo_indexable_pages.py.
    voices = voices_by_model(conn, hidden=hidden)
    for mv_id, canonical in registry:
        tallies["model"]["pages"] += 1
        if mv_id not in with_entries or not canonical:
            continue
        v = voices.get(mv_id, 0)
        if v >= need["model"]:
            tallies["model"]["indexable"] += 1
            # Public pages that show one model: its catalogue page (price, specs,
            # and since 2026-12-01 everything engineers reported it on).
            paths = [f"/ai-models/{canonical}"] if canonical in listed else []
            # ...and its alternatives in the picker (2026-10-21), the same evidence
            # asked as "what else works where this one does".
            # Only where the picker has something to offer: a model reported on for
            # metrics alone has no alternatives page (it would read "not found").
            if "/" in canonical and canonical in in_picker:
                paths.append(f"/alternatives/{alt_slug(canonical)}")
                with_alternatives[canonical.split("/", 1)[0]] += 1
            for path in paths:
                out.append({"path": path, "kind": "model", "voices": v,
                            "lastmod": mkey_lastmod.get(mv_id), "about": {"model": canonical}})

    # A PROVIDER'S ALTERNATIVES (2026-10-22): /alternatives/openai, once that
    # many of its models have an alternatives page of their own. Not when the
    # provider id is also a model's name - the picker reads a model first.
    for provider, n in sorted(with_alternatives.items()):
        if n >= r["provider_alt_min_models"] and names[provider] == 0:
            out.append({"path": f"/alternatives/{quote(provider, safe='')}", "kind": "provider_alt",
                        "voices": None, "about": {"provider": provider}})

    # MODEL TYPE PAGES (2026-10-21): /ai-models/image lists the image models
    # engineers reported on, and stays empty until one has a voice. Counted by
    # the page's own data (catalog_view's `types_voiced`, the number its type
    # chip shows), so the list and the page cannot disagree.
    voiced = catalogue.get("types_voiced") or {}
    for t, n in voiced.items():
        if n >= r["model_type_min_models"]:
            out.append({"path": f"/ai-models/{t}", "kind": "model_type", "voices": None,
                        "about": {"type": t}})

    # COMPARISONS, by the address the page names as its canonical
    # (web/src/compare/path.js `canonicalComparePath`): each model by its own
    # name, `provider--model` where two catalogued providers share it, the two
    # sorted, joined by `-vs-`.
    shared = Counter(i.split("/", 1)[1] for i in listed if "/" in i)

    def address_name(canonical: str) -> str:
        name = canonical.split("/", 1)[1]
        return name if shared[name] == 1 else canonical.replace("/", "--", 1)

    for a, b in sorted(pairs):
        if "/" not in a or "/" not in b:
            continue
        names = sorted((address_name(a), address_name(b)))
        out.append({"path": f"/compare/{quote(names[0], safe='')}-vs-{quote(names[1], safe='')}",
                    "kind": "compare_pair", "voices": None, "about": {"models": [a, b]}})

    # Approved posts only. A store that cannot be read raises
    # (`blog_store.StoreUnreadable`), so a failure is not read as "no posts".
    posts = blog_store.published(conn)
    # THE GUIDES HUB (2026-10-30): /blogs/guides, once an approved migration
    # guide exists for it to list.
    if any(((p.get("provenance") or {}).get("plan_key") or "").startswith("migration-guide:")
           for p in posts):
        out.append({"path": "/blogs/guides", "kind": "guides_hub", "voices": None})
    for post in posts:
        if post.get("slug"):
            out.append({"path": f"/blogs/{post['slug']}", "kind": "blog_post", "voices": None,
                        "lastmod": post.get("published_at")})

    # GLOSSARY TERMS (2026-10-20): reviewed copy in glossary.yaml, one page each.
    # A file that fails its checks raises (glossary.GlossaryError) instead of
    # silently listing no terms - the same rule as an unreadable blog store.
    from judge import glossary

    for term in glossary.load():
        out.append({"path": f"/glossary/{term['slug']}", "kind": "glossary_term", "voices": None,
                    "about": {"slug": term["slug"]}})

    # ASSISTANTS (2026-12-17, PROPOSED): the same voices and floor as a model
    # page, since an assistant is a registry row with the same evidence.
    from judge.config import assistant_groups
    from judge.news_reports import approved_addresses

    by_canonical = {c: mv_id for mv_id, c in registry if c}
    members = sorted({m for g in assistant_groups()["groups"] for m in g["members"]})
    for cid in members:
        v = voices.get(by_canonical.get(cid), 0)
        if cid in by_canonical and v >= need["model"]:
            # Each segment encoded, as web/src/api/index.js `modelPath` writes it.
            address = "/".join(quote(s, safe="") for s in cid.split("/"))
            out.append({"path": f"/ai-assistants/{address}", "kind": "assistant", "voices": v,
                        "about": {"model": cid}})

    # APPROVED ANALYSIS REPORTS (2026-12-17, PROPOSED): each approved by a person.
    for rep in approved_addresses(reports_conn if reports_conn is not None else conn):
        out.append({"path": f"/ai-news/reports/{quote(rep['slug'], safe='')}",
                    "kind": "analysis_report", "voices": None, "lastmod": rep["report_date"]})

    never = set(r["never"])
    paths = sorted((p for p in out if p["path"] not in never), key=lambda p: p["path"])
    return {"paths": paths, "tallies": tallies, "rules": r}
