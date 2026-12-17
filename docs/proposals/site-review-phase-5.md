# Site review, phase 5: what is left, and what each part needs

Proposed 2026-12-17 (anooj); decided the same day by Parvathi on #798 (end of this document). Nothing here is built.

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

**The newer public pages are held out of search on purpose, pending decisions
nobody has taken.** An open build saves only `STRUCTURAL_PATHS` in
`web/seo-build.js` (held equal to `always` in `contract/indexing.yaml` by
`tests/test_seo_indexable_pages.py`) plus `judge/seo.py`'s indexable list. A
public page on neither is `noindex` (`web/src/seo/pages.js` `noindexFor`), and
its head says why. On 2026-12-17:

| page | its head says | proposed |
| --- | --- | --- |
| `/ai-news` | not listed, so noindex | list it |
| `/ai-news-headlines` | "noindex until that is decided" | list it (every headline approved by a person) |
| `/ai-news/reports/:slug` | not listed | list each approved report (a person approved each) |
| `/ai-news/:key` (a story) | not listed | leave out: a story lives at most 30 days (`stories.max_days`), so its page would leave search within a month and answer "not found" after |
| `/discussions` | "INDEXABLE NOW", but it was never in `always`, so it was noindex too | list it |
| `/ai-assistants` and each assistant | "noindex like every unlisted page" | list the hub, and each assistant with `pages.model` voices on the public view, like a model page |
| `/ai-community` and each term | "noindex until that is decided" | your call: no recommendation from me until the reason it was held is known |
| `/ai-benchmarks` | "the sources' terms are not yet checked" | leave out until that check is done |
| `/evidence` | always noindex while the evidence feed is proposed (#558) | leave out |

My first draft of this section called these pages a defect, lists that fell
behind. That was wrong: each was left out with a stated reason, and on launch
day an unlisted page is both unsaved and `noindex`, which is consistent. What
IS missing is the decisions, and anything that would make the next new page
get the same treatment by default without anybody deciding.

**Proposed:**

1. Decide the table above, page by page. Each "list it" is a line in `always`
   (and `STRUCTURAL_PATHS`) or a page kind in `judge/seo.py`: a contract change
   for your review.
2. A test that fails when a public route in `web/src/App.jsx` is in no list and
   is not named, with its reason, as left out on purpose. A new page then
   cannot be left out by default: somebody writes down why.
3. A local `PRERENDER=1` build that renders every listed page, so "it saves
   them" is shown, not assumed.
4. Every new page in the internal sitemap, as the team rule asks.

Redirects such as `/ai-model-finder` need no file of their own. The Kite Pulse
pages are left to their owners.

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
  (release timeline). A goes first because its decisions are owed before
  launch, and its test stops the next new page being left out by default.
- **Phase 6:** E (the map) and D (news marks), after the decisions below.

## Decisions wanted

1. Part A's table, page by page: list `/ai-news`, `/ai-news-headlines`,
   `/discussions`, `/ai-assistants` (with each assistant), and each approved
   Analysis report? Leave out story pages, `/ai-benchmarks` and `/evidence`?
   And `/ai-community`: list it or keep holding it?
2. The split above: phase 5 = A, F, B, C; phase 6 = E, D?
3. The map: Option A (a counts table, no rule change)? And are missing coding
   tools added to the registry later, together with the Kite Pulse owners?

If the answers are yes, phase 5 changes `contract/indexing.yaml` only (part A),
and nothing in `CLAUDE.md`.

## Decided 2026-12-17, Parvathi (#798)

Her answers were given on the second commit, a minute before the part A
correction above was pushed. They read:

1. **Indexing: yes, as proposed.** The hub pages into `always`, and the
   per-item pages (Analysis reports and assistants) into the indexable list.
   News story pages stay out. **The exact list comes back to her** as its own
   reviewed contract change, naming every path it makes indexable, with a
   check that no page in it is empty in a pre-rendered build. Because her
   answer came before the correction, that change asks again, by name, about
   the three pages the correction moved: `/ai-benchmarks` (held for the
   leaderboards' terms), `/evidence` (noindex while the feed is proposed) and
   `/ai-community` (held until decided).
2. **The split: yes.** Phase 5 = A, F, B, C; phase 6 = E and D. A first.
3. **The map: Option A,** one counts table. Coding tools with no registry row
   are added later, with the owners of the pages that name them.

Also asked: for B, check the 100 models with more than one price before
anything is drawn; for C, keep the 47 undated models counted, never guessed.
