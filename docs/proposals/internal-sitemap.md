# The private sitemap and its change log (PROPOSED 2026-12-01)

For Parvathi's review with the `feat/internal-sitemap` PR. The contract part is
one new table, `internal_sitemap_page`
(`contract/migrations/20261201T1200_internal_sitemap_page.sql`), and its column
states.

## What the team asked for

Every page that has a link, and any content put on the site (including content
made automatically), listed in one private sitemap with an "updated on" date.
An agent reads it on a schedule and asks a person to approve what changed. It
is how the team reviews the site after the fact, so a page missing from it is a
page nobody approves.

## Why the existing sitemap does not do it

`web/seo-build.js` writes `/sitemap.xml` at BUILD time, and only when the site
is open (`SITE_URL` and `PUBLIC_SITE=1`). The live frontend is closed:
checked 2026-12-01, `robots.txt` is `Disallow: /` and `/sitemap.xml` is a 404.
Even when open it lists only the pages `judge/seo.py` finds worth indexing, and
changes only on a deploy. The new list reuses `judge/seo.py`'s answer for those
pages, so the two cannot disagree about them.

## Why a table

No content table records when it was last edited. No trigger anywhere maintains
an `updated_at`; `model_version.updated_at` is written by every registry poll
whether or not anything changed; `blog_post` and `news_report` have no
`updated_at` at all (their approval date is the nearest real one). Glossary
terms, catalogue specs and the hub pages have no date of any kind.

So the sitemap keeps its own record: for each page, a fingerprint of the data it
shows and of its code (its route component in `web/src` and everything it
imports), and when each last changed. A read of the sitemap that sees a
different fingerprint moves that date.

**What each content fingerprint covers** (#706 review, point 3). A page with an
API answer of its own is fingerprinted from that answer, asked in-process as
the page asks it - anonymously for a public page, signed in for a signed-in one:

| pages | fingerprinted from |
|---|---|
| the 23 fixed pages | every fixed API path the page's code reads, found from its imports (so `/ai-news` covers the approved edition, the reports and the stories) |
| `/ai-assistants/<id>` | `/assistants/<id>` |
| `/evidence/<id>` | `/feed?model=<id>` (first page) and `/feed/summary` |
| `/glossary/<slug>` | `/glossary-terms/<slug>` |
| `/ai-community/<key>` | `/community-trends/term/<key>` |
| `/ai-in-industries/<key>` | `/industry-ai/<key>` (first page of posts) |

The rest are fingerprinted from the data their page is built from, read once
for the family rather than once per page:

| pages | fingerprinted from |
|---|---|
| `/ai-models/<id>` | its catalogue row (prices, specs), its `/reports` rows, its freshness. Not `/model-catalog/<id>`: each call recounts every engineer voice on the board, and one per model made a build run past 30 minutes (2026-12-01) |
| a job's or capability's page | its own entry in `/reports`: every model's people, reports, platforms and positive / negative / neutral split |
| `/alternatives/...` | every `/reports` row of the model (or the provider's models), and its catalogue entry |
| `/compare/a-vs-b` | both models' `/reports` rows and catalogue entries |
| `/ai-models/<type>` | the catalogue entries of that type |
| `/blogs/<slug>` | the approved post as `/blog-posts` serves it |
| `/ai-news/reports/<slug>` | the approved report's public form |
| `/ai-news/<key>` | the story as the full News view groups it, and the approved edition's items for that story |
| `/news/<id>` | the headline's row in the News view |

A change that moves none of those inputs moves no date.

**What the date means, stated on purpose (rule 7):** the time a read of the
sitemap first saw the change - never earlier than the change, and as late as
the gap between two reads. Where the content records its own date and it is
newer (a blog's approval, a report's approval, a headline's publication, a
model's newest board entry), that date is used instead.

## What it does not do

- It reads no model and decides nothing the board computes (rule 2).
- It is not public: a key (`INTERNAL_SITEMAP_KEY`), `X-Robots-Tag: noindex`,
  `Cache-Control: no-store`, `Referrer-Policy: no-referrer`, and no OpenAPI
  entry. The key goes in the `X-Internal-Sitemap-Key` header, or, so the team
  can open the list in a browser, as `?key=` in the address (2026-12-02, the
  team's request; this reverses #706 review point 5). A key in the address
  reaches Railway's proxy logs and the browser's history; our own access log
  replaces it with `***`. Automated readers use the header. It lists page addresses and dates, public
  and signed-in, and no page content.
- A GET that writes, on purpose: reading the list is what records it. The only
  table written is this one.
- The signed-in mirrors (`/board/*`, `/models`, `/models/*`) and admin tools are
  not listed; `judge/internal_sitemap.py` `ROUTES` gives each one's reason, and
  a test fails when `web/src/App.jsx` gains a route not named there.

## Nothing unread is called removed

A family whose list cannot be read is left out whole, and a page whose own read
fails is left out; both are named in the header comment as "not read this
time" with the exception's type only (the message, which can carry a database
host, goes to the server log). Neither is reported as "no longer listed". The
"no longer listed" lines stop at 200 and then say how many more.

## Time and overlap

A build reads every page, so it is slow - measured in the PR. Railway's proxy
closes a request that sends no data for 5 minutes and allows 15 while data
flows (docs.railway.com, public networking specs and limits, read 2026-12-01),
so the response is streamed: the XML declaration at once, a newline every 20 s
while the list is built. A build that fails part-way ends with a comment naming
the failure and no `<urlset>`, so it cannot be read as a complete list. One
build runs at a time per process; a second read waits and then builds afresh.

## Order, and one unstable field

Measured on the shared database 2026-12-01, reading each source again
straight away: two sources return the same content in a different order on
every read, and one returns a different value.

- `/reports` returns tied sections and models in any order, and an assistant's
  page returns quotes that share a date in any order. Neither order is content
  (the report order follows from counts, which are fingerprinted; the quotes are
  newest first), so `ORDER_FREE` sorts their lists before hashing. Everywhere
  else order is content - the News editor's order is approved text.
- **A defect at the source:** three metric sections in `/reports` (`livemath`,
  `pass-at-k`, `terminal-bench-4-0`) came back under a different name on
  different reads, e.g. "Token volume" and "Accuracy". No job or capability did.
  Until `judge/reports.py` picks one name the same way every time (issue
  #707), a metric section's `name` is left out of the hash; with it left out,
  four reads gave one fingerprint. The workaround is removed when #707 is fixed.

## Known weaknesses

- **What a date counts** (rule 7): a change to the inputs in the tables above,
  first seen by a read. A change to anything else - a story page's related
  links, a headline page's related stories, a model page's newest reports
  beyond what its catalogue entry, `/reports` rows and freshness carry - moves
  no date. Families fingerprinted from list data can miss a change their page
  shows; the per-page ones cannot, short of `VOLATILE`.
- **The first read after the migration** lists every page for the first time.
  A page with no date of its own then shows that read's time; the header says
  how many, and `<mib:first-listed>` equals `<mib:content-updated>` on them.
- A field that changes on every read without the page changing would mark the
  page "updated" every time. `VOLATILE` names the ones known; a missed one is
  visible (the same pages every read) and fixed by adding it. The opposite
  error, a change not seen, would be invisible, which is why the fingerprints
  err this way (rule 8).
- A shared file every page imports (the header, the API client) moves every
  page's code date. That is true - every page changed - but it is noisy.
- `/news/<id>` is listed for the News contract's `max_days` window; older
  headlines keep their pages but leave the list.

## Who runs the migration

Whoever merges the PR, immediately after the merge, announced the same day.
Until then the sitemap still answers, with the content's own dates only, and
says so in its header comment.
