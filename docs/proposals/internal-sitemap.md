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
shows (from the same reader the page calls) and of its code (its route
component in `web/src` and everything that imports), and when each last
changed. A read of the sitemap that sees a different fingerprint moves that
date.

**What the date means, stated on purpose (rule 7):** the time a read of the
sitemap first saw the change - never earlier than the change, and as late as
the gap between two reads. Where the content records its own date and it is
newer (a blog's approval, a report's approval, a headline's publication, a
model's newest board entry), that date is used instead.

## What it does not do

- It reads no model and decides nothing the board computes (rule 2).
- It is not public: a key (`INTERNAL_SITEMAP_KEY`), `X-Robots-Tag: noindex`,
  `Cache-Control: no-store`, and no OpenAPI entry.
- A GET that writes, on purpose: reading the list is what records it. The only
  table written is this one.
- The signed-in mirrors (`/board/*`, `/models`, `/models/*`) and admin tools are
  not listed; `judge/internal_sitemap.py` `ROUTES` gives each one's reason, and
  a test fails when `web/src/App.jsx` gains a route not named there.

## Known weaknesses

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
