# Browser feeds: review of the local branch, 2026-12-10 (updated 2026-12-11)

Built on the local branch `feat/feed-browser` (worktree
`C:/Users/anooj/mib-feed-browser`): 54 commits from `ff028530` (2026-12-09
10:35) to `a42209c9` (2026-12-11 09:20), then `origin/main` merged in. **The PR
carries that work as ONE commit** (anooj, 2026-12-11), because several of the
local commit messages hold Jev's scores, which stay local (section 2). The
commit ids below, and in section 9, are that local history: they name the
change for whoever holds the branch, and do not exist on GitHub. Nothing
outside the new package, its contract file, three scripts, one test file,
this document and two PROPOSED entries in CLAUDE.md.

First written at 15:00 on 2026-12-10 and updated at 16:45 that day: the
scheduled runs, the six platforms added after 15:00 (one of them already
switched off), parsers 8 and 9, and what broke in that time. **Updated again
on 2026-12-11 at 09:45** for the first scheduled day: the morning slots moved,
Substack and GitHub parsed, X's translated and quoted posts, daily.dev's tags,
and what broke (section 6, "2026-12-11"). Section 10 is that day's summary.

This is written for a reviewer who has not followed the work. It says what was
built, why, what it measured, what broke, and which of the project's rules it
breaks or stretches. **The last part is the reason for the review**: nothing
here can reach `main` without a recorded exception in CLAUDE.md, and that
exception is a team decision, not a code review. The PR proposes the two
entries (section 7); they are not in force until it merges.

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

| Platform | Account | Feeds | Read by | State on 2026-12-10 16:45 |
| --- | --- | --- | --- | --- |
| X | @mibtesting | home ("For you" tab), following ("Following" tab) | parser, both markups | paused: X changed its page (section 6); 1 stop of 2 |
| Reddit | u/mibsocialtesting | home, joined (`r/a+b+...`, the 36 joined subreddits) | parser, new and old layout | resumed 16:20 after a halt; 2 stops in 7 days |
| Substack | @modelboard | home, notes | capture only | paused after my handler bug (section 6); 1 stop of 2 |
| daily.dev | @mibsocialtestingui | "For you" (one feed) | parser, since 16:34 | paused after my wrong address (section 6); 1 stop of 2 |
| GitHub | @mibsocialtesting-ui | feed (`/feed`) | capture only | 1 capture, of the wrong page (section 6) |
| dev.to | not named yet | home ("Relevant") | capture only | refused until its account is named |
| LessWrong | not named yet | front page ("Recommended") | capture only | refused until its account is named |
| Quora | not named yet | home | capture only | refused until its account is named; deferred |
| Medium | @mibsocialtesting | home | none | **off**: it blocks this browser (section 6) |
| Instagram | none | none | none | disabled |

LinkedIn was ruled out (a new account needs a government ID), Bluesky the team
is not interested in, YouTube already has the team's collector, and Instagram
waits (anooj, 2026-12-10). Discord was asked about and not started.

**How the six new platforms were chosen** (anooj, 2026-12-10: "we need more,
algorithm-centric platforms where we can do browser control"). Each
candidate's robots.txt was read that day with the board's User-Agent. Most
were ruled out by what they said:

| Ruled out | Why |
| --- | --- |
| TikTok | no answer from this machine (banned in India) |
| Facebook, Pinterest | `Disallow: /` for every agent |
| Tumblr | refuses its dashboard |
| Threads | `Disallow: /`, and needs an Instagram account |
| HackerNoon, Lobsters | robots.txt refuses them |
| Product Hunt | answered a plain request 403 |

anooj picked Medium, GitHub and Quora. Medium blocked the browser on its first
capture and was switched off. anooj then picked daily.dev, dev.to and
LessWrong in its place. Quora also answered a plain request 403, as Medium
had, and was put off until later.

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
- **Scheduled from 2026-12-11** (anooj, 2026-12-10: "start taking results from
  tomorrow, schedule runs when the system is off"). Windows Task Scheduler
  wakes the machine from sleep and catches up a slot missed while it was off.
  It wakes the machine on mains power only: anooj said no to waking it on
  battery. Section 3 has the times.
- **A refusal is final.** Medium's Cloudflare block was not worked around.
  Getting past it would mean changing the User-Agent or hiding the
  automation, which section 2's first rule forbids.
- **A new platform captures before it is parsed.** A platform with no parser
  runs `capture`, which saves the signed-in pages. Its parser is then written
  from those pages, never from a guess at the markup. daily.dev was the first
  to finish this step; Substack and GitHub followed on 2026-12-11.
- **These feeds take the whole post and classify it** (anooj, 2026-12-11).
  "A verbatim quote, checked by code" is the rule for the model fetch and its
  evidence feed (rule 1), and does not apply here: a session keeps each post's
  whole visible text, and the classifiers read all of it. What a page may show
  is still CLAUDE.md's "quote + attribution + link", and nothing here reaches a
  page.
- **The morning slots run after 9 am** (anooj, 2026-12-11), after the laptop
  slept through every scheduled slot of the first night (section 6).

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

**A capture** (`capture <p>`, for a platform without a parser) passes the
same guard, robots.txt check and lock, and scrolls the same way. It reads no
posts. It saves each page, and the JSON responses the page loaded, to
`<session>.capture.json.gz`. If the address leaves the feed it stops with
`left_feed`, which is a stop like any other. `run` refuses a capture-only
platform.

**Challenge pages.** Each platform lists the addresses and phrases that mean a
challenge or a lost sign-in. Cloudflare's "Sorry, you have been blocked"
(section 6, Medium) is now a stop phrase on every platform. A signed-out phrase
becomes a stop only once it has been checked against a signed-in page (rule 8).
That is why dev.to and LessWrong have none yet.

**The schedule** (`scripts/browser_feeds_scheduled.cmd`, tasks under `\MIB\`).
Each platform has three slots a day. The guard decides each slot exactly as it
decides a run by hand, so the third slot only catches up a missed one: the
daily cap is still 2. Nothing scheduled ever resumes a pause. Logs go to
`%USERPROFILE%\.mib-feeds\logs\<platform>.log`.

| Task | Runs | Slots (from 2026-12-12) |
| --- | --- | --- |
| x | run | 09:01, 13:05, 19:05 |
| reddit | run | 09:21, 13:25, 19:25 |
| substack | run (capture until 2026-12-11) | 09:41, 13:45, 19:45 |
| dailydev | run (capture until 2026-12-10 16:34) | 10:01, 14:05, 20:05 |
| github | run (capture until 2026-12-11) | 10:21, 14:25, 20:25 |
| quora | capture | 10:41, 14:45, 20:45 |
| devto | capture | 11:01, 15:05, 21:05 |
| lesswrong | capture | 11:21, 15:25, 21:25 |

The morning slots were 07:05 to 09:25 for the first night; none ran (section
6), and anooj moved them after 9 am. Each morning slot is 4 h 4 min before its
afternoon one, so a late morning run still leaves the 240-minute gap. Medium's
task was deleted when Medium was switched off. A platform whose account is not
named, or that is paused, is refused at each slot and the refusal is logged.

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
  session; it measured $0.0049 for 105 posts. Since 2026-12-11 it is also
  shown a quoting post's quoted words (`jev/2`) and a daily.dev card's tags
  (`jev/3`); the method is recorded on each session.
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
2026-12-10 at 15:00 and again at 16:45.

**Sessions.** There were 11 by 16:45: 4 X, 3 Reddit and 1 Substack, plus one
capture each of GitHub, Medium and daily.dev. 4 ended ok (3 X, 1 Reddit), 1
captured, and 6 did not (section 6). X has met **0 challenges** in 4
sessions and Reddit **0** in 3. Medium met one on its first page. (The 15:00
version of this line said 8 sessions and 5 ok. It was 7 and 4.)

| Session | Feed | Outcome | Organic of posts | Tier 1 | Tier 0 |
| --- | --- | --- | --- | --- | --- |
| x-20261209T110945 | home | ok | 35 of 40 | 1 | 10 |
| x-20261209T151231 | home | ok | 36 of 40 | 4 | 13 |
| x-20261210T103453 | home | ok | 35 of 40 | 5 | 6 |
| x-20261210T144936 | following | no_posts | 0 | - | - |
| reddit-20261209T143437 | home | ok | 34 of 40 | 3 | 15 |
| reddit-20261210T121245 | home | error at 33 posts | 28 of 33 | 0 | 12 |
| substack-20261210T135806 | home | error before reading | - | - | - |
| reddit-20261210T161301 | joined | no_posts (old layout; 25 on reparse, section 5) | - | - | - |
| github-20261210T154049 | home (wrong page) | captured | capture | - | - |
| medium-20261210T154542 | home | error: blocked | capture | - | - |
| dailydev-20261210T162514 | For you | left_feed (wrong address) | capture | - | - |

The last four rows ran after 15:00. Captures read no posts, so they have no
tiers.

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

**Reddit's old layout (parser 8).** The joined feed is one combined address,
`r/a+b+...`, and for that address Reddit serves its old page even while
signed in. The first joined session (reddit-20261210T161301) read 0 posts
(section 6). The page it kept now reads as 25 posts from 6 of the 36
subreddits:

- 15 text, 4 link, 3 video, 3 image;
- 0 ads;
- all 25 with a machine time;
- the 15 text posts marked cut, because the old listing shows a self post's
  title only.

That page holds 25 posts and a "next" link, and scrolling loads no more. **A
joined session therefore reads at most 25 posts** until the parser follows
"next", which it does not do.

**daily.dev (parser 9).** The one signed-in page kept
(dailydev-20261210T162514) has 16 articles. They read as 15 posts:

- 6 article cards, 3 video cards and 3 other posts;
- 3 ads, kept as promoted;
- all 12 non-ad posts with a machine time and an upvote count.

The 16th article is the "Happening Now" box, which is skipped. A post here is
a card for something published elsewhere, so its words are a title and
sometimes a summary, and every post is marked cut. Impressions are printed
rounded ("68K"). They are kept as printed and never turned into a number
(rule 3). Virality counts a comment as twice an upvote, the shape used for
Reddit.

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

After 15:00:

- **Reddit's joined feed read 0 posts and halted Reddit** (16:13, its second
  stop in 7 days). It was the old layout (section 5), not a sign-out. Parser 8
  (`2b8f0fc9`) reads it. Reddit was resumed after the halt at 16:20.
- **Reddit's resume note is a placeholder.** The resume at 16:20 recorded the
  note `<what you checked>` word for word: the placeholder from the command I
  gave, run unchanged. The guard accepts any note, so the record says a person
  checked the account and does not say what they checked. The rule that help
  text shows placeholders rather than runnable values assumed a placeholder
  would fail to run. Inside quotes it runs. The resume itself stands. Its note
  stays in the record as it is, since nothing here edits the state file by
  hand. Since 17:05, `resume`, `judge`, `acted` and `maker` refuse an empty
  note or one still holding a `<placeholder>`, by name, and write nothing
  (`state.person_note`). The help keeps its placeholders, because running one
  unchanged now fails.
- **Medium blocked the browser on its first capture** (medium-20261210T154542,
  15:45). Cloudflare's "Sorry, you have been blocked" was on all 3 pages it
  saved. No stop phrase matched it, so the session went on until its window
  closed and it ended as an error (stop 1 of 2). The phrase is now a stop on
  every platform (`09a3ffe0`). Medium is off (`aad3c0be`). It had refused a
  plain request with the board's User-Agent (403) the same day, so the
  block was consistent, not bad luck.
- **GitHub's first capture read the wrong page** (github-20261210T154049). I
  pointed it at `/`, which for a new account is now a "Home" page: a Copilot
  box, a getting-started checklist and a video playlist, with no feed. The
  feed is its own tab at `/feed` (`f6d215fd`; robots.txt allows it). The
  session ended `captured` and cost a session slot but not a stop. anooj
  pointed the problem out from a screenshot.
- **daily.dev's first capture stopped on my wrong address** (16:25). The
  contract named `app.daily.dev`; the app is at `daily.dev/`. The browser
  landed there signed in, and the capture stopped as `left_feed`. That is a
  stop (1 of 2) and a pause, caused by the contract, not by the platform
  (`06af0764`). The page it kept is the one parser 9 was written from.
- **My own scratch checks failed twice.** Python's robots.txt reader got a
  403 for daily.dev's robots.txt with its default User-Agent and read that as
  "everything refused"; the file itself allows `/`. Zero-width characters
  pasted from daily.dev's ad labels also got into the source. They are written
  as escapes now. Neither reached a session.

On 2026-12-11:

- **No scheduled slot ran on the first night.** The laptop uses Modern
  Standby and slept with its lid closed from 23:31 to 08:29; every task still
  read "has not yet run". Wake-to-run did not wake it. The morning's sessions
  were run by hand (08:34-08:42), and anooj moved the morning slots after 9 am.
- **Substack HALTED on my guessed address.** The contract named `/home` and
  `/notes`, neither read from a signed-in page. The guard picked `notes`;
  signed in, `substack.com/notes` redirects to `substack.com/`, and the capture
  stopped as `left_feed`, Substack's second stop in 7 days. It was not signed
  out. The feed is now `substack.com/` alone (`44615a24`), and anooj lifted the
  halt. It is the third guessed address in two days (GitHub's `/`, daily.dev's
  `app.daily.dev`), each costing a slot or a stop.
- **X's translated posts were read as empty.** X shows a translation ("Translated
  from German") in an element without the `lang` attribute, the only one the
  parser read. 4 of that morning's 32 organic X posts had no text, so they were
  tier 0 and Jev was not asked about them; I first called them videos with no
  caption, without opening the kept page. Parser 11 (`7af9f429`) reads them,
  and the session was re-read: 2 of the 4 moved to tier 3.
- **A quoting post was judged without what it quotes.** The parser recorded
  that a quote was there and not its words: 20 of 138 organic X posts over
  four sessions. Parser 11 keeps them (`quoted_post`); re-reading the four kept
  X pages left all 120 earlier posts' text unchanged.
- **daily.dev's tags were dropped.** 30 of the morning's 34 organic cards are
  a title alone, and the tags were most of the rest. Parser 12 (`a42209c9`)
  keeps them. Reddit's cards were checked the same way and drop only buttons.
- **A test started a real browser.** Once Substack had a parser, a test that
  used Substack as the "no parser" example launched Playwright and hung to the
  timeout. Those tests now use dev.to.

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

   The six platforms added after 15:00 were chosen because their robots.txt
   allows the feed page, so they sit closer to the existing exceptions. Two
   things still stretch the rule:
   - **dev.to** allows `/` but disallows `/search/feed_content?*`, the address
     its own page script loads the feed's posts from. The browser requests it,
     not this code, but it is still a disallowed path being read. The contract
     says so.
   - **daily.dev** declares `Content-Signal: ai-train=no, search=yes,
     ai-input=yes`. Nothing here trains a model. Jev reading a post is model
     input, which the signal allows.

   Quora allows only its home page (`Allow: /$`), and no question page is
   opened. LessWrong asks for `Crawl-Delay: 3`; the pauses are 4-9 seconds.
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
6. **It now runs unattended.** Until 2026-12-10 every session was started by a
   person at the machine. From 2026-12-11 the scheduled tasks start them, and
   no one is watching. The guard's limits and the stop on a challenge page take
   that person's place, which makes the stop phrases a gate (rule 8). Medium
   showed what a missing phrase costs: a block page went unnoticed for a
   whole session. Lifting a pause still needs a person.

**Before a PR** (2026-12-10): a CLAUDE.md exception agreed by the team,
Parvathi's review, the Jev entry, a rebase onto `main`, and the full suite.
**Where each stands on 2026-12-11:** the work has been reviewed by the
teammate (anooj); the exception and the Jev entry are in the PR as PROPOSED
entries in CLAUDE.md, in force only when it merges; `origin/main` was merged
in rather than rebased onto, so the local commit ids above stay valid; and the
full suite's result is in the PR description.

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
6. dev.to, LessWrong and Quora each need a parser written from their first
   signed-in capture; none has an account named yet. (Substack and GitHub were
   parsed on 2026-12-11.)
7. A joined Reddit session reads at most 25 posts, one old-layout page.
   Should it follow "next" to reach `posts_per_session`, or is 25 enough?
8. dev.to's feed loads from a path its robots.txt disallows (section 7).
   Should dev.to stay in the trial?
9. Quora answered a plain request 403, as Medium did before it blocked the
   browser. Is it worth setting up an account before checking whether Quora
   blocks this browser too?
10. daily.dev's tags now reach Jev but not the tiers: the relevance rules read
    a post's text only, so a title-only card tagged `#claude-code` stays tier 0.
    Should the rules read tags too? That is a contract change.
11. Should a feed address that has never been seen on a signed-in page have a
    first `left_feed` that does not count as a stop, so a wrong address costs a
    slot and not a halt (section 6, 2026-12-11)?
12. Rounded counts ("10K" on Substack, "50K" on daily.dev) are kept as text and
    are no number. Substack's own feed data, loaded by the page, holds the
    exact counts and full texts. Should a session keep that data?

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
d135cb57  this review
9b10cda7  scheduled sessions from 2026-12-11
0f3743a2  Medium, GitHub and Quora, capture only
8c2d770c  Medium trial account
98fd0252  GitHub trial account
f6d215fd  GitHub's feed is /feed, not the dashboard
09a3ffe0  Cloudflare's block page is a stop on every platform
aad3c0be  Medium off; it blocks this browser
39889960  daily.dev, dev.to and LessWrong in Medium's place
cebfca81  daily.dev trial account
2b8f0fc9  Reddit's old layout (parser 8)
06af0764  daily.dev's app is at daily.dev/, not app.daily.dev
11cb40b0  daily.dev parser (parser 9); daily.dev sessions run
ad5bc578  this review, updated for the afternoon
a1e20181  refuse an empty or placeholder note
5a166e2e  morning slots after 9 am
44615a24  Substack's feed is substack.com/, one feed
4cf40cee  Substack and GitHub parsers (parser 10); both run
7af9f429  X's translated posts and quoted posts' words (parser 11)
a42209c9  daily.dev's tags and "Must-read" label (parser 12)
```

## 10. 2026-12-11, the first scheduled day

The morning's sessions, run by hand because no slot ran (section 6). Counts
are from the session records after the re-reads at parsers 11 and 12.

| Session | Outcome | Organic of posts | Tier 1 | Tier 0 |
| --- | --- | --- | --- | --- |
| x-20261211T083428 | ok | 32 of 40 | 2 | 9 |
| reddit-20261211T083736 | ok | 34 of 40 | 3 | 12 |
| substack-20261211T083937 | left_feed: halted (section 6) | - | - | - |
| dailydev-20261211T083945 | ok | 34 of 40 | 0 | 15 |
| github-20261211T084114 | captured: 11 pages of `/feed`, 6 cards | capture | - | - |

X, Reddit and daily.dev each met **0 challenges**. Jev answered every organic
post of the three (its scores stay local). The midday sessions were set to
start at 12:34, once the 240-minute gap allowed, and are the first full runs
of Substack and GitHub.

**Substack (parser 10)**, written from the morning's kept page: notes,
publication posts and chats; the "people to follow" box is skipped. 6 items.
Where a count is printed in full it matches the page's own feed data; "10K"
and "2K" are rounded and kept as text. The Comment number is every reply at
any depth (4 of 4 against the feed data's `descendants_count`). Pictures:
counting `c_limit` images gave 7 of 7 and 1 of 1. Substack's own "AI-assisted"
label is kept. The time is a title ("25 Nov 2026, 9:43 am") with no offset, so
`created_at` is None.

**GitHub (parser 10)**, from the same morning: each `/feed` card by its own
data (`data-hydro-view`: card type and resource id), nested trending cards
read apart. 6 cards: 4 merged pull requests, 2 trending repositories; the
kept copy re-reads to the same 6 ids.

**Re-reading every kept page at parsers 11 and 12** changed the text of no
post outside the cases in section 6: X 120 of 120 earlier posts unchanged,
Reddit 40 of 40, daily.dev 40 of 40.

## 11. Parvathi's #743 review, 2026-12-11

Her seven conditions and two smaller points, and what this branch did with
each. The terms-related ones were answered by the team's direction: the team
is not concerned by the platforms' terms and directed this work to go ahead.

| # | Condition | What changed |
| --- | --- | --- |
| 1 | Official routes first; a closed list | The entry names the official routes and says why each misses what this lane studies: they give a platform's posts, not the order and mix its ranking shows this account. Every listed platform stays, Quora included. |
| 2 | Nothing reaches a reader | Condition 6 now closes it: the feeds are for discovery, and showing a browser-read post on a page is a separate change. |
| 3 | No X or Reddit text to Jev until the terms are read | Answered by the team's direction; Jev reads every platform's posts. |
| 4 | Jev's spend in `spend_ledger` now | Built: stage `browser_feed`, migration 20261211T1200, `spend` (and after each `run` and `jev`). Local ledger file first; `backfill_telemetry.py --apply` sends the rows once the migration has run. |
| 5 | A platform's objection ends it | Built: a block, suspension or verification page, a rate-limit message, or a 403 or 429 from the feed switches the platform off; `resume` refuses; only `stops.objections_cleared` in the contract (a reviewed change) turns it back on. A sign-in page still only pauses. |
| 6 | Steering has a stopping point | Condition 8 of the entry: 20 sessions per platform from 2026-12-12; Tier 1 and 2 together at least twice their share before then, or the steering acts stop. |
| 7 | Who accepted the risk | anooj (2026-12-09), on the team's direction (2026-12-11). |
| - | It already runs while "not in force" | Both entries now say it runs as a local trial. |
| - | Trial handles in a public contract | Intended (anooj kept them, 2026-12-11). |
| - | CI Lint, F402 in `collect/benchmarks/parse.py` | Not changed here; its own small PR. |

**Jev's spend backfilled.** `spend` wrote a row for every answered call
still on a session record. The calls replaced when posts were asked again
(4 X quoting posts and 34 daily.dev posts after the re-reads, and the
Reddit repeat asked for a baseline, which was never put on a record) are not
on any record; they were added from the kept copies of the records before
those re-reads, so the ledger holds each call once. Over every session to
the morning of 2026-12-11: 536 calls on the records and 144 replaced ones,
**680 calls, $0.0328 as OpenRouter reported, none unpriced**, in the ledger
file on that machine until the migration lets them reach the table.

The first try at this wrote 680 rows with only 21 distinct ids: an answer from
before that day carries no time or tokens of its own, so every answer of one
session hashed to the same row id, and the table's ON CONFLICT DO NOTHING
would have kept one per session. Each row's `run_id` is now
`<session>/<OpenRouter's generation id>` (a test pins one id per call), and
the file was rebuilt before anything was sent.
