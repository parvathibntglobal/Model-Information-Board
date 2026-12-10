# Browser feeds: review of the local branch, 2026-12-10

Branch `feat/feed-browser`, worktree `C:/Users/anooj/mib-feed-browser`.
34 commits, `ff028530` (2026-12-09 10:35) to `653fbcb9` (2026-12-10 15:01).
Branched from `b1457e8e`; `origin/main` is now at `8ef371c4`, so a rebase
comes before any PR. Not pushed, no PR. 27 files, 9,753 lines added, nothing
outside the new package, its contract file, two scripts and one test file.

This is written for a reviewer who has not followed the work. It says what was
built, why, what it measured, what broke, and which of the project's rules it
breaks or stretches. **The last part is the reason for the review**: nothing
here can reach `main` without a recorded exception in CLAUDE.md, and that
exception is a team decision, not a code review.

## 1. What it is

The board's collectors read platforms through APIs. No API we hold says what a
platform's **ranked feed** shows an account: what X's "For you" puts first, or
what Reddit's home page surfaces. That ranking is the platform's judgement of
what is interesting, and it is the one thing the keyword searches cannot see.

This branch reads that feed the way a person does. A logged-in browser opens
the feed of one trial account, scrolls slowly, saves what the page showed, and
stops. A person then reviews the posts and steers the account by hand
(follows, bookmarks, "Not interested"), so the feed can be measured as it
moves toward the posts the board wants.

| Platform | Account | Feeds | State on 2026-12-10 15:00 |
| --- | --- | --- | --- |
| X | @mibtesting | home ("For you" tab), following ("Following" tab) | paused: X changed its page (section 6) |
| Reddit | u/mibsocialtesting | home, joined (`r/a+b+...` from the seed list) | allowed from 16:12; joined not yet run |
| Substack | @modelboard | home, notes | capture only; paused after my handler bug (section 6) |
| Instagram | none | none | disabled |

LinkedIn was ruled out (a new account needs a government ID), Bluesky the team
is not interested in, YouTube already has the team's collector, and Instagram
waits (anooj, 2026-12-10). Medium and Discord were asked about and not started.

## 2. Decisions, with who made them

- **Discipline, no disguise** (anooj, 2026-12-09). anooj accepted that the
  platforms' terms forbid this and the accounts can be blocked. The answer to
  that risk is restraint: no hidden automation flag, no random mouse, no fake
  likes or watching to look human, no fingerprint changes, no IP rotation, no
  challenge solving, no second account. There is no setting that turns any of
  it on. The contract file's header says so.
- **The browser says who it is.** Its user agent is the installed Chrome's own,
  with the board's `modelboard/0.1 (+contact URL)` appended. The language and
  time zone are the machine's real ones (en-IN, Asia/Kolkata).
- **A person signs in, in plain Chrome.** Signing in through Playwright was
  refused by X ("restricted your login") and by Google ("browser not secure"),
  so `login` opens ordinary Chrome on the profile with no automation at all.
  Sessions then run through Playwright on that profile.
- **A person does every action that changes the account.** The tool never
  likes, follows, bookmarks, joins or subscribes. It produces a review page,
  a person acts in the account's own browser, and `acted` records what they did.
- **"Adopt every useful mechanism from the team's platform, and do not worry
  about the rules for now"** (anooj, 2026-12-10). This covers the local branch
  only. Section 7 lists what it stretches.
- **Model and picture results stay local** (anooj, 2026-12-10). Jev's scores
  are not in this document for that reason.

## 3. How a session runs

```
scripts/browser_feeds.py run x [--feed following]
  1. retention   clear the words of sessions older than 30 days
  2. guard       may this platform run now? every reason, not only the first
  3. feeds.pick  the feed whose last start is oldest (or --feed)
  4. robots.txt  asked and recorded beside the posts (section 7: recorded, not obeyed)
  5. lock        one browser at a time across all platforms
  6. browser     the platform's own profile, goto the feed, select the tab
  7. scroll      up to max_scrolls; a reading pause of 4-9 s each time;
                 each snapshot checked for a challenge page and for having left the feed
  8. Feed        posts in the order the feed FIRST showed them, up to 40
  9. expand      click "Show more" on cut posts of tiers 1-3, at most 8
 10. close       then, with the browser closed:
                 relevance tiers, picture text (shadow), Jev (shadow),
                 velocity, junk flags, the random sample, the review page
```

**The guard** (`guard.py`, pure functions) holds per account: 2 sessions a
day, 240 minutes between starts, quiet hours, and a platform that met a
challenge, an error or an empty page is **paused** until a person runs
`resume <p> --note "..."`. Two stops in 7 days **halt** it. There is no
override flag, and lifting a pause is a person's step, never the tool's.

**What is kept** (`state.py`), all under `BROWSER_FEEDS_DIR`, which must sit
outside any repository (`data_dir()` refuses one inside):

- `<session>.json`: the record. Guard and robots answers, every snapshot's
  time and address, the posts with their labels, counts and flags.
- `<session>.posts.html.gz`: each post's own element, once, with icons
  removed. About 51 KB a session against 28.7 MB of full pages (measured on
  the first X session: 24 pages, 41 posts). `reparse` re-reads it, so a
  parser or rule change is re-run without fetching anything.
- `<session>.page.html.gz`: the last full page, **only** when a session did
  not end ok, so a person can read why.
- After 30 days the words go: the two `.gz` files are deleted and the record
  keeps only ids, positions and labels. Verdicts and the review page hold no
  post text, so they outlive the clearing.

## 4. What is done with each post

Everything below decides **nothing** unless it says so. That is rule 8 applied
throughout: an unmeasured check ships as a recorded field, never a gate.

- **Relevance tiers** (`relevance.py`). These are the Industry AI lane's own
  rules, `collect/industry_ai/rules.py`, run unchanged, so "Tier 1 in the feed"
  and "kept by the lane" mean the same thing. Tier 1 is AI + an industry + a
  priority content type; 2 is AI + an industry; 3 is AI and no industry; 0 is
  no AI term. `filtered` is the lane's own filters. `ad` is the feed's own
  label. Two additions:
  - `maker`: a company posting about its own product is never Tier 1, while a
    person writing how they use it is (anooj, 2026-12-09). Leaderboard
    accounts posting other models' scores are exempt.
  - Registry model names (308, read once into a local file) count as AI terms.
- **Show more** (`session._expand_new`). Cut posts in tiers 1-3 are clicked
  open, at most 8 a session, so their tier comes from the whole text.
- **Picture text** (`pictures.py`, shadow). Tesseract reads the first picture
  of each photo post, fetched by a plain request with the board's User-Agent,
  with robots.txt asked for every hop. Only the words are kept, and they
  change no tier. What the tier would have been is recorded as `would_be`.
- **A random sample** (`sample.py`). 15 posts a session, every tier present
  getting a minimum, seeded by the session id and written once. A person
  judges them useful or not on the review page (`verdicts.py`). This is the
  ground truth that every other signal is measured against.
- **Jev** (`jev.py`, shadow). TypeSafe Jev 1.14 on OpenRouter's decisions
  endpoint is asked three frozen questions per organic post after the browser
  closes. Code checks every answer and stores a bad one as `invalid`. The
  review page never shows it, so judging stays blind. The cap is $0.05 a
  session; it measured $0.0049 for 105 posts.
- **The team's mechanisms**, read from their collection repo on 2026-12-10 and
  each adapted where our data differs (the module notes say where):
  - velocity tiers (`virality.py`), the X tier rule;
  - junk flags (`junk.py`), the skip rules, with word-boundary matching instead
    of substring;
  - account trust (`trust.py`), the channel trust rule, as follow / unfollow
    suggestions;
  - their 17 X categories as a second Jev question;
  - SELECTED / SKIPPED (`importance.py`), the multi-signal composite. Code
    decides, a missing signal is left out rather than scored 0, and there is no
    lookahead.

  All of these are shadow. None is on the review page.
- **Steering and trend** (`review.py`, `trend.py`). The review page lists posts
  to bookmark or mark "Not interested" and accounts to follow. `trend` puts
  each session's tier mix beside what a person did after the session before.
  It computes no trend line.

## 5. What it measured

Every figure is a count from the session records in `~/.mib-feeds`, read on
2026-12-10 at 15:00.

**Sessions.** There were 8: 4 X, 2 Reddit, 1 Substack and 1 more X. 5 ended
ok, 3 did not (section 6). X has met **0 challenges** in 4 sessions and
Reddit **0** in 2.

| Session | Feed | Outcome | Organic of posts | Tier 1 | Tier 0 |
| --- | --- | --- | --- | --- | --- |
| x-20261209T110945 | home | ok | 35 of 40 | 1 | 10 |
| x-20261209T151231 | home | ok | 36 of 40 | 4 | 13 |
| x-20261210T103453 | home | ok | 35 of 40 | 5 | 6 |
| x-20261210T144936 | following | no_posts | 0 | - | - |
| reddit-20261209T143437 | home | ok | 34 of 40 | 3 | 15 |
| reddit-20261210T121245 | home | error at 33 posts | 28 of 33 | 0 | 12 |
| substack-20261210T135806 | home | error before reading | - | - | - |

Tier 1 on X went 1, 4, 5 over three home sessions while the seed list grew from
2 accounts to 15. That is **three sessions of one feed**, and the feed also
moves on its own (news, time of day), so it is not evidence that steering
works. It is the first three rows of the table that will be.

**Verdicts, random sample only** (the fair measure; each tier is its own
figure, and rare tiers are drawn more often on purpose, so the rows do not add
up to a feed rate):

| Tier | X: useful of judged (posts in tier) | Reddit: useful of judged (posts in tier) |
| --- | --- | --- |
| 1 | 4 of 4 (10) | 1 of 3 (3) |
| 2 | 5 of 5 (6) | 2 of 3 (3) |
| 3 | 7 of 11 (55) | 10 of 11 (27) |
| 0 | 4 of 12 (30) | 2 of 11 (27) |

X is 3 sessions and Reddit 2. One reading stands out:

- **Tier 0 is not "useless"**: 4 of 12 on X were judged useful. Tier 0 means
  no Industry AI term, and that list misses models named without their maker
  and robotics words.
- So no tier-0 count may drive an unfollow.

All verdicts, including posts a person picked rather than the sample (not a
fair measure): X 48 useful of 84 judged, Reddit 28 of 72.

**Show more:** 16 clicked and 16 expanded over the two X sessions that had it.

**Picture text** (X, organic photo posts with a picture link):

| Session | Read with kept words | Would change tier |
| --- | --- | --- |
| x-20261209T110945 | 11 of 13 | 3 |
| x-20261209T151231 | 6 of 9 | 0 |
| x-20261210T103453 | 16 of 16 | 3 |

Tesseract reads "AI" as "Al". Whether that counts as "AI" is open.

**X's new page (parser 7, this morning's change).** The 24 articles of the
kept Following page (16 top-level, 8 nested) read as 16 posts:

- 2 ads;
- 6 reposts, 2 of which quote another post;
- 2 cut at "Show more";
- views unknown on all 16.

The Following tab was confirmed selected on that page.

## 6. What broke

- **X changed its page between 10:34 and 14:49 on 2026-12-10.** The Following
  session read 0 posts and paused X (stop 1 of 2). This was not a logout: the
  tab was selected and 24 articles were on the page, but none carried the
  marker the parser looked for. Parser 7 (`653fbcb9`) reads both markups.
  What the new page no longer gives:
  - **a machine time.** The time is now text ("7h"), so `created_at` is None
    and velocity records those posts as missing their time. It is not guessed.
  - **views.** The count is None, never 0.
  - **a link on ads.** Ads now have none, so they are kept under a hashed id.

  **X will halt on one more stop**, so the next X run must be watched.
- **My Substack capture failed on its first run** (`d9d3f161`). The response
  handler was a bound builtin (`list.append`), which Playwright cannot wrap.
  It cost a session slot and paused Substack (stop 1 of 2). The fix was
  reproduced and checked offline before committing. Substack has not yet
  captured anything.
- **Reddit's second session ended at 33 posts.** The window was closed by
  hand, by accident (anooj's resume note). It is recorded as an error and a
  stop, as it should be.
- **Signing in through Playwright was refused** by X and Google on day one
  (section 2).
- **`seed-move` once wrote a draft's top group into the seed list** after a
  pasted block re-ran on a missing header (observation 0037). It now refuses
  a group that is not in the draft, by name, and never writes an account twice.

## 7. What it breaks in CLAUDE.md, and what it needs before any PR

This is the part that needs a decision. **These are conflicts, not oversights.**

1. **The stack decision: "official APIs and public feeds only, no scraping,
   robots.txt respected".** This reads a logged-in page, and x.com,
   reddit.com and instagram.com answer `User-agent: *` with `Disallow: /`
   (read 2026-12-09). The contract sets `on_disallow: record`. Each session
   asks robots.txt and writes down the refusal, **and then runs anyway**.

   The existing exceptions (benchmarks, link previews, reel audio, picture
   text) all keep "robots.txt is always asked, and a refusal is final". This
   one cannot, by design. It would be **the first exception with a login and
   the first that does not obey robots.txt**, so it needs its own entry,
   written by the team. Substack's `substack.com/home` is allowed by its
   robots.txt.
2. **Rule 2, model callers.** Jev is a model asked about every post. It is in
   shadow, local and off every page, and it still needs its own recorded entry.
   Tesseract is the same kind of reader the picture-text exception already
   names, applied to a second lane.
3. **Rule 3.** `importance.py` computes a composite score. It is printed only
   by the CLI, never on a page or in a payload, and decides nothing, which is
   inside the rule. If it ever orders or filters anything, it needs the first
   exception's four conditions.
4. **Platform text on disk.** Post words from X and Reddit are kept for 30
   days on one machine, never in the repository or the database. The review
   page carries links and labels only.
5. **Rule 8.** Every signal here is shadow. The verdict counts in section 5
   are the start of the measurement that could promote one. None has been
   promoted.

**Before a PR:** a CLAUDE.md exception agreed by the team, Parvathi's review,
the Jev entry, a rebase onto `main`, and the full suite (not only
`tests/test_browser_feeds.py` and `tests/test_lane_boundary.py`, which pass:
1,268 tests on 2026-12-10).

## 8. Open questions

1. Should this leave the branch at all, given item 1 of section 7? If it should
   not, it can stay a local measurement tool and nothing below matters.
2. Should picture "Al" count as "AI"?
3. Should a maker account posting other models' scores (one Vals AI chart so
   far) follow the leaderboard exemption?
4. Models named without their maker, and robotics words, leave posts in tier 0.
   Should these be flags first, measured by the sample's tier-0 row?
5. X's time is now text. Should an hour-rounded time be computed from the
   snapshot time and recorded as an estimate, so velocity works again? Today
   it records "missing".
6. Substack needs a parser written from its first capture, once it has one.

## 9. Commits

```
ff028530  read a logged-in account's ranked feed, slowly
cae2928d  real locale and time zone
eb1a75ef  load .env before reading BROWSER_FEEDS_DIR
435499d1  data-folder test no longer reads the developer's .env
576b3a8a  login opens plain Chrome, no automation
dac454b4  each session records the seed list's accounts
d67111d0  seed-move
d35d3475  small kept copy for 30 days; relevance per session
383883ab  step C: the steering review page
1c8a662f  a maker posting its own tool is never Tier 1
b4cb5219  leaderboards stay; format, length, age per post
d8afee78  a person's useful / not useful verdict
c909556a  Show more; retract a verdict
d0bda1a5  help shows placeholders, never runnable verdicts
487ac226  random sample and verdict buttons
59a0b4bb  picture text, shadow
268e0d8b  registry model names as AI terms
d41c2df6  D: tier mix by session
c71f0806  Reddit seed list path
fe9b116e  Reddit trial account
3a3553e8  Jev trial script
83d48b73  Jev trial lint
b4040f05  Jev shadow on every session
d1e3f364  engagement counts (parser 6)
663c33d5  velocity tiers (shadow)
f149de65  junk flags (shadow)
1d61603e  account trust
7260af0c  the 17 X categories as a Jev question
713b4207  SELECTED / SKIPPED composite (shadow)
55fb44c9  X Following tab; Reddit joined feed
8c552a4a  Substack, capture only
110dc1b2  Substack trial account
d9d3f161  capture handler fix
653fbcb9  X's second markup (parser 7)
```
