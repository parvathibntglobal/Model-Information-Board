# Site review, phase 5: what is left, and what each part needs

Proposed 2026-12-17 (anooj), for Parvathi's review. Nothing here is built.

Phases 1 to 4 of the 16 December site review are merged (#780, #782, #790,
#796, with #794 and the phase 4 follow-ups). This document lists what is left
of the review, what the board holds for each part, and proposes which parts
make phase 5. Every count below was taken on the shared database, read-only, on
2026-12-17, unless it says otherwise.

Decisions wanted are at the end.

## What is left

| part | from | rule question? |
| --- | --- | --- |
| A. Search engines see blank pages | the review's last item | no; one contract list (`contract/indexing.yaml` `always`) |
| B. Price history on a model's page | phase 3, not built | no: measured values (rule 3) |
| C. Release timeline | phase 3, not built | no: dates |
| D. News marks on a model's weekly line | phase 3, not built | no: counted |
| E. One map of models, assistants and coding tools | the review's second idea | depends on its form |
| F. #791: an opened week counts per side | the #790 review | no |

The Kite Pulse sample dashboard stays with its owners, as decided on #787.

## A. Search engines see blank pages

**What the live site serves today.** Fetched 2026-12-17 the way a crawler does
(plain HTTP, no script): `robots.txt` is `Disallow: /`, and `/`, `/ai-models`,
`/ai-news`, `/ai-benchmarks`, `/blogs` and `/glossary` are all the same
3,942-byte shell with `noindex, nofollow` and no heading. That is the site
being closed on purpose: `web/prerender.js` saves finished pages only when the
build is open (`SITE_URL` + `PUBLIC_SITE=1`) or `PRERENDER=1`, and the deployed
build sets neither. Opening the site is the launch decision, not this phase.

**The defect is in what the open build would save.** The pages saved are
`STRUCTURAL_PATHS` in `web/seo-build.js` (11 paths, last changed 2026-12-01)
plus `judge/seo.py`'s indexable list (model pages, alternatives, compare pairs,
blog posts, glossary terms, job pages). Public routes added since are in
neither, so on the day the site opens they would still reach a crawler empty:

- `/ai-news`, `/ai-news-headlines`, `/ai-news/reports/:slug`, `/ai-news/:key`
- `/ai-benchmarks`, `/ai-community` and `/ai-community/:key`
- `/ai-assistants` and each assistant's page
- `/evidence` and `/discussions` (both public reads in `judge/gate.py`)

Redirects such as `/ai-model-finder` need no file of their own. The Kite Pulse
pages are left to their owners.

**Proposed:**

1. Add the hub pages to `STRUCTURAL_PATHS` and to `always` in
   `contract/indexing.yaml` (a contract change: your review).
2. Add per-item pages to `judge/seo.py` with a floor, but only where the
   address is stable. Yes for approved Analysis reports (fixed slugs) and
   assistants. **Not for news story pages**: a story's key is its lead
   headline's slug, and a story exists for at most 30 days
   (`contract/news_sources.yaml` `stories.max_days`; `judge/news_stories.py`
   `find_story`), so every story page would leave search within a month and
   answer "not found" after it. The News page itself is listed instead.
3. A test that fails when a public route in `web/src/App.jsx` is on no list and
   not named as left out on purpose, so the lists cannot fall behind again.
4. A local `PRERENDER=1` build that renders every listed page, so "it saves
   them" is shown, not assumed.
5. Every new page in the internal sitemap, as the team rule asks.

## B. Price history

`pricing_history` holds 1,303 rows for 335 models, observed 2026-08-20 to
2026-12-16. 100 of those models have more than one distinct (input, output)
price. Updates lists only 3 price items, so **before drawing anything**, count
how many of the 100 are real price changes and how many are tier or rounding
differences. Then: a step line per model, the price as listed at each date it
was observed, each step dated. No smoothing and no forecast.

## C. Release timeline

`model_version.release_date` is set for 342 of 389 models (2025-07-08 to
2026-12-15). A dated strip on the Models hub, newest first. The 47 undated
models are counted and named below it, never placed at a guessed date (rule 6).

## D. News marks on a model's weekly line

Stories name their models when they are grouped (`judge/news_stories.py`); no
story-to-model table is stored. A mark would sit on the week a story about the
model was first reported and link to the story. **Check first** how often a
story's model list is right: the review found one story showing another model's
counts (fixed in #780).

## E. One map of models, assistants and coding tools

The registry has 389 models, 235 of them with any report. The assistants
(`contract/assistant_groups.yaml`):

- "works for you": 31, of which 8 have reports and 23 are not tracked;
- workspaces: 2, both with reports;
- coding builders: 5, all with reports (337 reports in all).

**Option A (recommended): one table, three groups.** Models, assistants and
coding tools as row groups. Columns: reports, people, newest report and the
shared working-against-problems bar. "Not tracked", "no reports" and "too few
to say" are each drawn as themselves (rules 4 and 6). Counts only, no rule
change.

**Option B: a 2-D positioning map.** Its axes would be computed figures (a
share, a score), which rule 3 allows only on Compare. Not recommended.

Coding tools the Kite Pulse pages name but the board has no registry row for
can appear only after rows are added. That is a shared-database write and
touches pages others own, so it is not in this phase without a decision.

## F. #791

Measure first: in how many shown weeks the opened week's neutral figure differs
from its column's. Then option (a) or (b) from the issue. A small change.

## Proposed split

- **Phase 5:** A (search engines), then F (#791), B (price history) and C
  (release timeline). A goes first because it is the only part that would be
  broken on launch day.
- **Phase 6:** E (the map) and D (news marks), after the decisions below.

## Decisions wanted

1. The hub pages into `always`, and the per-item pages (Analysis reports and
   assistants; not news story pages, which last at most 30 days) into the
   indexable list?
2. The split above: phase 5 = A, F, B, C; phase 6 = E, D?
3. The map: Option A (a counts table, no rule change)? And are missing coding
   tools added to the registry later, together with the Kite Pulse owners?

If the answers are yes, phase 5 changes `contract/indexing.yaml` only (part A),
and nothing in `CLAUDE.md`.
