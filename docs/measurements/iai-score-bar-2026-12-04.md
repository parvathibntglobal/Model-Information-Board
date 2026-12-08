# The show bar (iai-15), measured 2026-12-04

**What was decided.** anooj, 2026-12-04: the Industry AI lane keeps too many
discussion posts and too few uses, tool reviews, how-tos, news and research. Code
gives each kept post points, and a post below a bar is left out of what the pages
show. It is still counted. anooj chose the version that catches more wanted posts at
about the same share wanted.

**Changed 2026-12-07, after Parvathi's #719 review (point 1).** The points that ship
were fitted on all 446 kept posts, so their own figures in section 3 are in sample.
What was checked out of sample is a different pair (points from the first two pools,
bar +1). So the bar now applies to the AI in industries pages only, where a post below
it is counted and not listed (its own tab was removed on 2026-12-07; the rows stay).
Community trends, the News page's community posts and
the Analysis writer's material do not read it until a fresh pool, labelled before
anyone looks at scores, has checked these points.

**What this file is.** Counts only. The labelled posts stay outside the repository,
because they hold post text. The tools that produced these counts read the shared
database read-only and wrote no row.

## The populations

Every figure below is drawn from these three hand-labelled pools. anooj labelled
each post "would a reader want it? (yes/no)" and gave a type of their own.

| Pool | How it was drawn | Posts | Kept by today's rules | Wanted among kept |
| --- | --- | --- | --- | --- |
| 2026-11-29 | posts the code typed `discussion` (community trends hid them) | 200 | 199 | 41 |
| 2026-12-01 | posts community trends' show rule passed | 99 | 98 | 56 |
| 2026-12-04 | a stratified draw from the whole collection: 150 kept, 50 dropped | 200 | 149 | 64 |

"Kept by today's rules" means re-judged by the iai-14 pipeline. It differs from the
stored verdict on one 2026-12-04 post, which a removed term dropped
(`iai-collection-pool-2026-12-04.md`).

**Neither of the first two pools is a sample of the collection.** The rules
themselves chose them, so a rate measured on them answers a question about those
rules. Only the 2026-12-04 pool was drawn without them. It is the one the
out-of-sample check below uses.

## 1. The type label is the main reason discussion dominates

The code typed 106 of the 149 kept posts in the 2026-12-04 pool `discussion`. Under
anooj's types, those 106 posts were:

| anooj's type | Posts |
| --- | --- |
| discussion | 35 |
| news | 18 |
| selling something | 11 |
| not about AI | 10 |
| a question | 9 |
| use case | 7 |
| how-to | 5 |
| tool or product | 5 |
| research | 3 |
| tool review | 2 |
| junk | 1 |

Under anooj's types, here is how many of the pool's 149 kept posts a reader wanted:

| anooj's type | Wanted |
| --- | --- |
| research | 7 of 7 |
| tool or product | 16 of 17 |
| use case | 9 of 11 |
| news | 17 of 21 |
| how-to | 6 of 8 |
| question | 2 of 10 |
| discussion | 6 of 36 |
| selling something | 0 of 15 |
| not about AI | 0 of 20 |

The type is nearly the whole answer when it is right. The code's type is wrong on
most of the posts it calls discussion. Better type patterns, especially for news,
questions, promotion and posts not about AI, would help most. They are the next
change, not this one.

## 2. The score

**The signals.** Each signal is something code can see in a post:

- the code's type;
- its length in words (under 60, 200 or more);
- two or more numbers;
- only generic AI words (`generic_ai_only`);
- a question in its opening;
- a link post;
- three or more emoji;
- its platform.

**How the points were fitted.** A logistic fit against "wanted", rounded to whole
points. No language model takes part (rule 2).

**Signals that were tried and added little.** Out of sample, these were tried:

- a news-site or paper or repository link;
- a selling cue;
- three or more hashtags or mentions;
- a specific AI name;
- a watched source.

Together they added little to the out-of-sample AUC below; none was checked one at
a time against the noise between folds. Two of them were fitted at 0 in the final
points and are left out of the contract: naming a specific AI, and coming from a
watched source.

**How well the score ranks wanted posts above unwanted ones (AUC).** 0.5 is chance
and 1.0 is perfect.

| Fitted on | Checked on | AUC |
| --- | --- | --- |
| the 2026-11-29 and 2026-12-01 pools (297 kept) | the 2026-12-04 pool (149 kept) | 0.68 |
| all 446 kept posts, 5-fold cross-validation | the same 446 | 0.77 |

The out-of-sample figure is the one to quote. The cross-validated one is higher
because the first two pools are easier: each is mostly one kind of post.

**The points in the contract** (`contract/industry_ai.yaml`, `score`), fitted on all
446 kept posts, with `bar: 0`:

| Signal | Points |
| --- | --- |
| type news | +3 |
| type research | +2 |
| link post | +2 |
| platform Hacker News | +2 |
| type tool or product | +1 |
| type how-to | +1 |
| type use case | +1 |
| 200 words or more | +1 |
| two or more numbers | +1 |
| under 60 words | -1 |
| only generic AI words | -1 |
| opens with a question | -1 |
| three or more emoji | -1 |
| platform Bluesky | -1 |
| platform Instagram | -2 |
| platform GitHub | -3 |

**"Under 60 words" is not counted for Dev.to** (`score.words_under_60_skip`,
anooj, 2026-12-07). We store a Dev.to article as its title, description and tags,
never its body, so every Dev.to post is under 60 words, and the count measures our
storage, not the author. In a local harvest on 2026-12-06 all 40 kept Dev.to posts
were under 60 words (median 32.5), and the bar held back 32 of them. On the
2026-12-04 pool's 9 kept Dev.to posts (6 wanted), in sample, the bar now passes 5
instead of 3. Both extra posts were unwanted. The 3 wanted posts it holds back stay
held back, because each also shows "only generic AI words". The pool's figures in
section 3 change by those two posts: 82 pass instead of 80, still 50 of them wanted.
Nine posts settle nothing. The change rests on what the signal reads, and the next
fresh pool re-checks it.

"Two or more numbers" counts a model's version number too ("GPT-5.6"). It was
fitted counting that way, so it is a weight measured as it behaves, not a check
that a post has a figure (rule 12).

## 3. What the bar changes

**Out of sample: the fair comparison.** Points fitted on the 2026-11-29 and
2026-12-01 pools, checked on the 149 kept posts of the 2026-12-04 pool, which hold
64 wanted posts:

| Rule | Posts shown | Wanted among them | Wanted posts caught |
| --- | --- | --- | --- |
| today's type rule (how-to, use case, tool, research, news) | 43 | 26 (60%) | 26 of 64 |
| the score, bar at +1 | 79 | 46 (58%) | 46 of 64 |

The bar shows about the same share of wanted posts and catches far more of them. It
is **no cleaner** than the type rule: about four in ten shown posts still fail a
reader's test. anooj chose this trade on 2026-12-04 ("more wanted posts").

**In sample: the contract's points with `bar: 0`.** These posts were among the 446
the points were fitted on, so these rates flatter the bar:

| Pool | Kept | Pass the bar | Wanted among them |
| --- | --- | --- | --- |
| 2026-11-29 | 199 | 87 | 30 |
| 2026-12-01 | 98 | 93 | 55 |
| 2026-12-04 | 149 | 80 | 50 |

In the 2026-12-04 pool the bar holds back 69 kept posts, and a reader wanted 14 of
them.

**Community trends' own population.** Of the 2026-12-04 pool's AI Watch posts, 34
pass every other part of community trends' show rule (the hidden flags, the hidden
domains, the held-back platform), and a reader wanted 12 of them:

| Rule | Posts shown | Wanted among them |
| --- | --- | --- |
| today's type rule | 10 | 6 |
| the bar | 17 | 10 |

This is in sample and small. Since 2026-12-07 community trends does not use the bar
(#719 review), so `contract/community_trends.yaml` keeps its 2026-12-01 hand check
(100 checked, 57 wanted) and its type rule.

## Rule 8: what this measurement can and cannot carry

- **The bar decides only what a page shows, never what is counted.** A post under it
  stays `kept`. Each card counts it, its domain page says how many it does not list, and
  community trends counts it in the totals. So a wrong call hides a post, and never
  makes an absence look like a finding (rule 4).
- **The out-of-sample check's population was not chosen by the bar** or by any rule
  upstream of it: the 2026-12-04 pool was drawn from the whole collection, kept and
  dropped alike. It is one pool of 149 kept posts. The 95% interval on the bar's
  58% (of 79 posts shown) is about ±11 points, and on the type rule's 60% (of 43)
  about ±15. The two shares cannot be told apart, and the two catches (46 and 26
  of the same 64 wanted posts) can.
- **What decides whether the bar stays: a fresh pool labelled after iai-15 runs.**
  Draw it the way the 2026-12-04 pool was drawn, without looking at the bar. Compare
  the posts the bar passes with the posts it holds back. That pool was drawn and
  labelled on 2026-12-07; section 4 has the result.

## 4. The fresh pool, 2026-12-07: the check the bar was waiting for

**How it was drawn.**
- **Source:** a local harvest of 2026-12-06/07, labelled by this branch's code. It is
  not the shared database, which was paused until 9 Dec.
- **The draw:** 150 kept posts, stratified by arm (keyword, watch) and platform. Every
  post of the three earlier pools was excluded.
- **Platforms:** Bluesky 71, Reddit 41, Hacker News 27, Dev.to 11. **The harvest held
  no X, GitHub or Instagram posts, so the points for those platforms are not checked
  here.**
- **The labels:** anooj labelled every post before seeing any score: the type, "would
  a reader want it?", and a new column, "a real opinion, experience or evidence?".
  65 of the 150 were wanted.
- **The bar's verdict:** the stored `below_score_bar` flag agrees with the verdict
  recomputed from the contract's points on all 150 posts.

| Rule | Posts shown | Wanted among them | Wanted posts caught |
| --- | --- | --- | --- |
| the shipped points, `bar: 0` | 83 | 48 (58%, ±11) | 48 of 65 |
| today's type rule (how-to, use case, tool, research, news) | 40 | 27 (68%, ±15) | 27 of 65 |

(±: the 95% interval on the share.)

**It is the 2026-12-04 trade again.** The bar catches far more wanted posts (48
against 27 of the same 65). The two shares cannot be told apart. The bar's 58% matches
the out-of-sample 58% in section 3, so the method held on posts it never saw.

**What the bar holds back:** 67 posts, 17 of them wanted (25%, against 58% among those
it shows).
- anooj marked all 17 as a real opinion, experience or evidence.
- **13 of the 17 are Bluesky posts.** Of Bluesky's 71 posts, 20 were wanted; the bar
  shows 21 of the 71, and 7 of those 21 are wanted.
  - Each of the 13 carries Bluesky's −1, and 12 of them also carry "under 60 words".
  - A Bluesky post is at most 300 characters, so like a Dev.to post its length says
    more about the platform than the author.
  - Without Bluesky's point, 6 of the 13 would pass, and the bar would show 32
    Bluesky posts, 13 of them wanted.
  - This is one pool and one platform. It is the first thing to re-fit, not a change
    made here.
- 7 of the 17 are discussions. The bar shows 2 of the 9 discussions anooj wanted.

**By platform:**

| Platform | Posts | Wanted | The bar shows | Wanted among them |
| --- | --- | --- | --- | --- |
| Bluesky | 71 | 20 | 21 | 7 |
| Reddit | 41 | 20 | 27 | 19 |
| Hacker News | 27 | 17 | 27 | 17 |
| Dev.to | 11 | 8 | 8 | 5 |

**Wanted, by anooj's type:**

| anooj's type | Wanted |
| --- | --- |
| research | 6 of 6 |
| tool review | 3 of 3 |
| use case | 10 of 11 |
| tool or product launch | 19 of 22 |
| news | 9 of 12 |
| how-to | 7 of 12 |
| opinion or discussion | 9 of 41 |
| question or help request | 2 of 13 |
| promotion or ad | 0 of 15 |
| not about using AI | 0 of 11 |
| spam or junk | 0 of 4 |

**The column that predicts "wanted" best is "a real opinion, experience or
evidence?":**

| Labelled | Wanted |
| --- | --- |
| yes | 62 of 91 (68%) |
| no | 3 of 59 (5%) |
| a discussion, yes | 9 of 27 |
| a discussion, no | 0 of 14 |
| selling something, yes | 24 of 27 |
| selling something, no | 1 of 20 |

Selling is not what makes a post unwanted. Selling with nothing behind it is. One
person gave both labels, so part of this agreement is that person's consistency.

**anooj's idea in code (in-sample patterns, frozen before these labels):**
- **The detectors:** a first-hand use case, a reasoned view in a discussion, and a
  sales pitch. Their points (+2, +2, −3) are added to the shipped points.
- **What they find:**
  - use cases: 4 of 11;
  - promotions: 4 of 15, against 10 of 15 in sample, where the patterns were written;
  - reasoned views: they mark 21 posts, and anooj called 19 of them real opinion,
    experience or evidence.
- **Added to the bar,** they show 88 posts, 50 of them wanted, and 4 promotions
  instead of 6. Two posts either way is within the noise of 150.
- **As an ORDER within the posts shown,** they bring use cases to the top: 6 in the
  first 25, against 2 under the shipped points alone. The first 25 hold 20 wanted
  posts under the idea and 22 under the shipped points. Ordering the same posts by
  engagement puts 16 wanted posts there, and a random order about 18.

What it decides:
- The bar's method holds out of sample, with the Bluesky cost above.
- Whether community trends should read the bar is now a decision for anooj and
  Parvathi, on these numbers. Until then, the 2026-12-07 note at the top stands.

The detectors and the pool's counts are outside the repository, with the labelled
posts.

## The points never leave the code

The score is computed in `collect/industry_ai/score.py`, compared with the bar there,
and discarded. Only the flag `below_score_bar` is stored. No payload field, tooltip
or page carries a post's points. The pages say in words what the bar rewards (rule
3; see the PROPOSED note under rule 3 in CLAUDE.md).

## 5. "Most useful first": anooj's idea as an order (2026-12-07)

A domain page's Kept list can be sorted "most useful first" (`sort=useful`). The order
uses the bar's points plus the three pattern signals of section 4
(`score.order_points`: use case +2, reasoned view +2, selling pitch −3). It is an order
only:
- the bar never reads those three points;
- no post is hidden;
- no stored label changes.

**Measured on the same blind pool,** over the 83 posts the shipped bar shows (48
wanted), averaged over 200 orders of tied posts:

| Order | Use cases in the first 25 | Wanted in the first 25 | Wanted in the first 50 |
| --- | --- | --- | --- |
| points + order points (most useful first) | about 6 | about 20 | about 35 |
| the bar's points alone | 2 | 22 | about 36 |

Section 4 measured the order over 88 posts: the shown set if the bar also read the
three signals. The bar does not, so these 83 are what the page lists.

The trade: use cases move to the top, and a few other wanted posts drop below 25th.

**How it is built (iai-16).**
- **The pipeline stores the signals' names.** Since iai-16 it stores each kept post's
  signals (`iai_item.score_signals`): the bar's and the order's, by name, never their
  points.
- **The view sums the points only where it sorts.** `judge/industry_ai/view.py` sums
  the contract's points inside the Kept tab's `ORDER BY` and selects nothing of it
  (rule 3, first exception).
- **The page says in words what the order rewards.**

**Checks run on the local harvest the pool came from:** the signals the pipeline
stored for the 150 pool posts equal the frozen ones on all 150.

**Two limits:**
- **Posts labelled before iai-16 have no signals recorded.** They come after every
  placed post, newest first, and the page says how many (rule 6). A run relabels the
  collection, except posts whose text retention has already cleared.
- **The default stays newest first.** anooj chooses whether to change it.

## 6. The order check: each domain's first screen, labelled blind (2026-12-07)

Section 5 measured the order on the pool it was designed from. This section measures
it as a reader meets it: the first 25 posts of each domain's Kept tab, under "most
useful first" and under newest first.

**The population.**
- **Where:** the local harvest of 2026-12-06/07, relabelled with iai-16.
- **Which domains:** the 10 domains that had kept posts in that harvest. It covered
  one group of domains; the other 10 listed nothing.
- **How the lists were taken:** from the page's own function
  (`industry_ai_domain_view`, `scope=kept`).
- **What was labelled:** 262 distinct posts from the two orders' first 25s. Three
  domains list fewer than 25 posts (design_creative 14, leaders_founders 19,
  personal 12), so there both orders hold the same set in a different order.
- **How:** anooj labelled them blind. The rows were shuffled, with no rank, list,
  domain or signal shown. Posts labelled in an earlier pool kept their earlier labels.
- **How posts are counted:** a post listed under two domains is counted once per
  domain, as each page shows it.

**The first posts of each domain, summed over the 10:**

| First posts of each domain | Wanted, most useful first | Wanted, newest first | Promotions, most useful first | Promotions, newest first |
| --- | --- | --- | --- | --- |
| first 5 (50 posts) | 33 (66%) | 18 (36%) | 3 | 10 |
| first 10 (100 posts) | 56 (56%) | 41 (41%) | 12 | 19 |
| first 15 (146 posts) | 78 (53%) | 59 (40%) | 20 | 28 |
| first 25 (220 posts) | 111 (50%) | 100 (45%) | 38 | 40 |

**By domain, wanted in the first 10:**
- **Higher under "most useful first" in 6 domains:**
  - media: 8 against 1;
  - sales_support: 9 against 5;
  - retail: 7 against 4;
  - data_analytics: 7 against 5;
  - leaders_founders: 6 against 4;
  - design_creative: 2 against 1.
- **Equal in education:** 6 and 6.
- **Lower in 3 domains:**
  - marketing: 3 against 4;
  - security_it: 6 against 8;
  - personal: 2 against 3.

**Where the two first-25s hold different posts,** the posts only "most useful first"
listed were wanted more often:
- sales_support: 10 of 11, against 4 of 11;
- education: 10 of 20, against 9 of 20.

**What does the work.** Each domain's whole Kept list, re-ordered by the stored
signals under each set of points, newest first among equals:

| First posts of each domain | Newest first | The bar's points only | Bar points + `order_points` |
| --- | --- | --- | --- |
| first 5 | 18 of 50 | 33 of 50 | 33 of 50 |
| first 10 | 41 of 100 | 53 of 98 | 56 of 100 |
| first 15 | 59 of 146 | 77 of 144 | 78 of 146 |

The middle column's denominators are short because 2 of its posts were in neither
labelled list and carry no label.

Most of the gain over newest first comes from the bar's points. The three order
signals add 0 in the first 5s and 3 in the first 10s, within what one labeller's
262 posts can tell apart. They do change the order: 9 of the 10 domains' first 10s
differ between the two point sets.

**The three patterns, on posts they were not tuned on (all 262):**

| Signal | Posts it marks | Of them, what it looks for | Found, of all |
| --- | --- | --- | --- |
| `use_case_story` | 19 | 1 use case | 1 of 7 use cases |
| `selling_pitch` | 15 | 8 promotions | 8 of 48 promotions |
| `reasoned_view` | 11 | 8 with real substance | 8 of 138 with real substance |

**The larger finding: 80 of the 262 posts these pages show (31%) were never wanted.**
- 48 are promotions and 32 are not about AI. anooj wanted none of them.
- The bar lets them through, and `selling_pitch` finds 8 of the 48 promotions.
- Use cases are rare in this harvest: 7 of 262. So the signal the idea cares about
  most has few posts to lift.

**Limits:**
- one local harvest;
- 10 of the 20 domains;
- one labeller.

Most domains list fewer than 35 kept posts, so this measures the order within a short
list more than which posts reach a first page.

**Bluesky in the order (Parvathi, #726 review; measured 2026-12-08).** The question: do
the bar's points, Bluesky's −1 among them, push Bluesky's wanted posts down this order?
The same population and method as the table above: each domain's whole Kept list,
re-ordered by the stored signals, newest first among equals. 307 listed posts (a post
counted once per domain), 230 of them Bluesky; 186 of those carry a label, and 78 are
wanted.

| Order | Wanted, first 5s | Wanted, first 10s | Wanted Bluesky posts in their domain's first 10 |
| --- | --- | --- | --- |
| newest first | 18 of 50 | 41 of 100 | 33 of 78 |
| bar points + `order_points` (as first built) | 33 of 50 | 56 of 100 | 20 of 78 |
| every platform point left out | 28 of 50 | 50 of 100 | 30 of 78 |
| only Bluesky's −1 left out (as shipped) | 35 of 50 | 57 of 100 | 24 of 78 |

Every post in the first 5s and 10s carries a label, under all four orders.

**They are pushed down,** so the order now leaves Bluesky's −1 out of its sum
(`score.order_leaves_out`) until the platform points are re-fitted: #719's decision
held the bar back for the same reason. The bar itself still reads it. Leaving every
platform point out lifts Bluesky most, but it costs 5 wanted posts in the first 5s,
because Hacker News's +2 and GitHub's −3 also do work. Most of the remaining gap is
`words_under_60`: Bluesky's 300-character limit makes most of its posts short. The page
note says so.

**Files.** The labels and the scripts that read them stay outside the repository,
because the workbook holds post text:
- the order check: `export_top25.py` (the export), and `compare_orders.py`,
  `decompose.py` and `bluesky_check.py` (the reads), with their outputs beside them;
- the blind pool: the 2026-12-07 pool's folder.
