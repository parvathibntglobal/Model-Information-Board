# Proposal: the latest discussions on a public page

**Proposed 2026-12-21 by anooj. Not built.** Merged as a proposal (#811); the
review's answers are in "Review answers" at the end. It needs Parvathi's review for
three reasons:

- it goes past the fifth exception's condition 6 ("nothing read this way
  reaches a reader");
- it adds a public surface to `contract/publication.yaml`;
- it needs a migration.

## What anooj asked for

> "Also we have to find a mechanism to showcase other platforms data in an
> effective manner, in or not in the home page but we have to put the latest
> discussions in our public page."

The public site shows new YouTube videos every day, through the YouTube lane's
approved articles. It shows nothing that the other platforms' feeds surface:

- The browser feeds read X, Reddit, GitHub, daily.dev and Substack every day.
  Everything they keep stays on one machine (condition 6), or on the signed-in
  Admin (the admin copy).
- AI Watch's public page, `/ai-community`, shows term counts and the posts
  from its own listed accounts and communities, collected through APIs. It
  does not show what the platforms' own feeds put in front of a reader, which
  is the thing the browser feeds exist to see.

## The idea in one sentence

**The feeds choose WHICH posts, a person approves each one, and only the
platform's own embed or an official source supplies WHAT a reader sees.** No
text read through the browser reaches the page.

That keeps condition 6 true in substance. The browser read stays discovery.
What reaches the page is the same object any reader could open from the
platform's own sanctioned display or public feed: a post id with its link, and
a title and author from that official source.

## What the feeds select today

Measured 2026-12-21 over the session records on the feeds' machine
(`~/.mib-feeds/sessions`). The population is every session from 9 to 18 Dec
2026 that carries a selection: 32 sessions, counting non-promoted posts only.

| Platform | Sessions | Posts read | SELECTED | Days with a session |
|---|---|---|---|---|
| x | 6 | 205 | 150 | 4 |
| reddit | 8 | 240 | 133 | 7 |
| daily.dev | 8 | 274 | 146 | 5 |
| substack | 6 | 131 | 67 | 5 |
| github | 4 | 25 | 10 | 4 |
| **all** | **32** | **875** | **506** | |

So the feeds select about 100 posts a day: too many to show, and too many for
a person to approve one by one. This proposal does not publish the selection.
A person **picks** a few posts from it each morning.

The feeds have also stopped for days without anyone seeing. When checked on
21 Dec, no browser feed had had a good session since 17 Dec (X since 14 Dec).
Three platforms were paused, and their scheduled tasks still reported success
(#810). A page built on the feeds must say when they last ran, or a
stall reads as a quiet day (rule 4).

## How it would work

### 1. Candidates (on the feeds' machine, after each session)

A post becomes a candidate when all of these hold:

- it is SELECTED in its session's record;
- it is not promoted;
- it is no older than `max_age_days` (proposed: 3);
- it is from a platform this proposal lists.

For each candidate, code gets what the page would show **from an official
source, never from the browser read**:

| Platform | What the page shows | Where it comes from |
|---|---|---|
| x | the platform's official embed | the post id only (X for Websites) |
| reddit | the platform's official embed | the permalink only (Reddit's embed) |
| substack | title, author, publication, date, link | the publication's own RSS feed, matched by the post's URL |
| github | repository, its description, the event (released, created) and a link | GitHub's REST API (`GET /repos/{owner}/{repo}`); a new call, since `collect/adapters/github.py` calls only the search API today |

These fetches follow the general rules: official APIs and public feeds only,
robots.txt asked, identifying User-Agent.

A candidate whose official source does not answer, or does not hold the post
(for example, an RSS feed that has dropped it), is **not offered**. It is
recorded as `no_official_source`, never shown with browser-read text instead
(rule 12: no fallback that succeeds on the wrong input).

The candidate row goes to the board with the admin copy. It also carries the
selection's reason and the post's first 280 characters, for the person
choosing in Admin only, under the admin copy's existing retention. The public
read never selects those two columns, and a test pins that (as
`tests/test_yt_lane_never_reaches_the_deployed_board.py` does for the lane).

### 2. A person picks (in the deployed Admin, each morning)

Admin -> Browser sources -> To do (#807) gets a "Discussions" list: today's
candidates, grouped by platform, with the selection's reason. The person picks
up to `daily_cap` posts (proposed: 10 a day across all platforms) and may
strike any picked post later.

It is built like the decision path the lane already has on the deployed board
(`POST /admin/lane/decisions`), with one difference. A pick takes effect on
the board at once, because the public read is on the board. The lane reads
picks back at its next sync only to stop offering the same post again. Within a platform, Admin may order the candidates by the
selection's importance. That order never reaches a public payload, and the
public page has its own order (below).

**The model proposes, the person decides** (rule 2). Nothing is public on the
model's word, and nothing is public on a timer either: a day with no picks
shows no new posts.

### 3. The public page

The page is `/ai-discussions`, under the Community menu beside
`/ai-community`. It lists the picked posts from the last 14 days, **newest
first by the post's own time**. No score is shown, and no score orders the
list (rule 3).

- **X and Reddit** appear only as the platforms' official embeds, loaded when
  the reader asks (the `assistants_page` pattern: "loaded when the reader
  asks. No text, link, handle or subreddit typed by us"). Before that the
  row shows only "A post on X" or "A post on Reddit" and the date, which is
  what `embed_only` already allows.
- **Substack and GitHub** appear as title, author or owner, date and a link,
  all from the official source. There is no body text.
- **Above the list, in words:** what this is ("posts the platforms' own feeds
  showed to the accounts we read with, that a model marked worth reading and a
  person picked"), and what it is not (a sample of what people say, or a
  ranking).
- **One line of counts, as totals only:** "N posts picked from M the feeds
  selected, from K they read, in the last 7 days". No per-platform split, as
  `publication.yaml` requires.
- **"The feeds last read: <date and time>."** When that date is older than a
  day, the page says the feeds have not run, which is distinct from "nothing
  picked today" (rule 4).

### 4. A home-page rail

The three most recent picks appear under the home page's video section, with
a link to `/ai-discussions`. X and Reddit picks show as a card ("A post on X,
2 hours ago") that opens the page, not as an embed on the home page, so the
home page loads no third-party script.

## What it stores

The new board table is `feed_discussion`. A row is never deleted, only
withdrawn with a reason.

| column | holds | read by |
|---|---|---|
| `platform`, `post_id`, `url` | the post's identity and link | the public read, Admin |
| `posted_at` | the post's own time, as the platform gives it | the public order |
| `session_id`, `selected_at` | which session selected it | Admin, the counts |
| `official_title`, `official_author`, `official_source_name`, `official_fetched_at` | from RSS or the API; NULL for X and Reddit | the public read (Substack, GitHub) |
| `candidate_reason`, `candidate_excerpt` | the selection's reason; the post's first 280 characters | **Admin only**; cleared after `retention.clear_text_after_days` |
| `state` | `candidate`, `picked`, `struck`, `withdrawn`, `no_official_source` | both |
| `decided_by`, `decided_at`, `note` | who picked, struck or withdrew it, and why | Admin |

**The migration:** the PR that adds it says in its body who runs it on the
shared database and when, as the convention requires.

## What changes in the rules

All of these are proposed with the code PR, not taken here.

1. **The fifth exception, condition 6**, gains one sentence. A SELECTED post
   that a person picks may reach a public page:
   - as its platform's official embed (X, Reddit); or
   - as a title, author, date and link that code took from that post's
     official source (RSS, a platform API).

   Its text, as the browser read it, never reaches the page. The browser read
   stays discovery; it chooses which posts, not what is shown.
2. **`contract/publication.yaml`** gets a `discussions_page` block. It follows
   `assistants_page`: `embed_only: [reddit, x]`, `held: [bluesky]`, and no
   quote form, because this page quotes nothing.
3. **A new contract file, `contract/feed_discussions.yaml`**, holds
   `max_age_days`, `daily_cap`, the page's 14-day window and the platforms.
   Every key is required, with no default in code (rules 5 and 12).

## Not in this proposal

- **daily.dev.** Its posts link to articles on other sites, and the
  title would have to come from the article's own page. That needs the News
  page's link-preview exception extended to these links: a separate decision.
  It joins in phase 2 if that is agreed.
  **Update, 2026-12-21 (feat/discussions-dailydev, PROPOSED):** no other site
  is needed. daily.dev's own Public API answers for its own post (title,
  source, author when named, time, daily.dev link), with the account holder's
  token, so daily.dev joins as an official source like GitHub's API. The open
  question moves: that API's host answers robots.txt with `Disallow: /`, and
  whether robots.txt governs an authenticated official API is the reviewer's
  call. Details in contract/feed_discussions.yaml `platforms`.
- **dev.to, LessWrong, Quora.** These are capture-only today, with no
  selection yet. dev.to and LessWrong have official APIs, so they fit the
  same pattern later.
- **AI Watch's posts.** They are Parvathi's page and her collection. Whether
  `/ai-discussions` and `/ai-community` should become one page is question 1
  below.
- **Any model call.** This adds none. The selection already runs, and the
  official fetches cost nothing.

## Questions for the review

1. **One page or two?** A separate `/ai-discussions` keeps the two
   collections' rules apart. A "From the feeds" section on `/ai-community`
   puts everything community-related in one place.
2. **Embeds loaded on request** (as on the assistants page), or on render (as
   in blog posts)? On request is proposed, because X's and Reddit's scripts
   set cookies.
3. **`daily_cap` of 10 and `max_age_days` of 3:** right for a page meant to
   be fresh every day?
4. **Withdrawal on request.** A poster who asks to be removed gets their post
   withdrawn by a person, with the request as the reason. This matches the
   video articles' `--withdraw`.

## Order of work, if agreed

1. Contract files, migration, and the candidate writer on the feeds' machine:
   the official fetches for Substack and GitHub, plus X and Reddit ids.
2. The Admin "Discussions" list, with pick and strike.
3. The public page, with its words and counts, and the home rail.
4. A week of picks. Then measure how many candidates each day had no official
   source, and how many picks were later struck, before anything changes.

## Review answers (Parvathi, #811, 2026-12-21)

**Principle: yes, to a code PR, on conditions.** A post that a person picks
may reach a public page only as its platform's official embed, or as a title,
author, date and link that code took from its official source.

- **Q1:** a separate `/ai-discussions`, under the Community menu.
  `/ai-community` and its collection stay as they are.
- **Q2:** embeds load when the reader asks, as on the assistants page.
- **Q3:** `daily_cap` 10 and `max_age_days` 3, as starting values. They are
  reviewed after a week of picks, with how many candidates had no official
  source and how many picks were struck.
- **Q4:** a person withdraws a post when its poster asks, with the request as
  the reason.

**Her conditions for the code, and where each is met:**

1. **The rule wording is its own reviewed change**, with its exact text,
   before any code that reads a candidate row merges. This is the PR that
   adds `contract/feed_discussions.yaml`, the `discussions_page` block in
   `contract/publication.yaml` and the sentence in CLAUDE.md's fifth
   exception, condition 6. The code PR is stacked on it.
2. **The feeds' state is on the page from the first day**: "The feeds last
   read: ..." and the "not run" wording (`feeds_stale_after_hours`).
3. **The public read never selects `candidate_reason` or
   `candidate_excerpt`**, and a test pins it. A second test, over the public
   payload's keys, pins that no browser-read text reaches any public field.
4. **Whose accounts.** The feeds read with trial accounts made for the trial,
   one per platform, never a person's own. Each is named in
   `contract/browser_feeds.yaml` (`account_label`), with the date it was made.
   The page names none of them. A pick shows a post that a platform's feed put
   in front of one of those accounts, so a reader can learn, at most, the kind
   of post the account is shown. That follows from what the account follows,
   and a person chose those follows for the trial (the `seed_list` files).
   Nothing about a person is revealed, because no person's account is read.
5. **A struck or withdrawn post leaves at once.**
   - A strike or a withdrawal is a write through the API, and any successful
     API write empties the public pages' cache (`contract/page_cache.yaml`).
     That cache is the longest one in front of a public read: `fresh_seconds`
     300, at most `max_age_seconds` 3600 for a change made outside the API.
     A strike is made through the API, so neither applies to it.
   - nginx sends every page with `Cache-Control: no-cache`.
   - The build's pre-rendered HTML (`web/prerender.js`) would otherwise keep
     a post until the next build. So the page's saved HTML carries no post
     (`prerender_posts: false`): the list, and the home rail, are fetched live.
6. **Who runs the migration:** whoever merges the code PR, announced the same
   day.
