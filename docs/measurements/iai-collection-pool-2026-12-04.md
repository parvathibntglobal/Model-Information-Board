# The collection pool, 2026-12-04: 200 posts labelled by hand

A record, taken 2026-12-04. Counts only: the pool and its labels hold post text
and stay outside the repo.

## The pool

200 `iai_item` rows first seen in the 7 days before 2026-12-04 12:19 UTC, with
some text, drawn from the staging database on main 3ff2e56 (pipeline iai-13).
Posts in the 2026-11-29 and 2026-12-01 pools were left out. The draw order inside
each cell is md5(id || "2026-12-04"), so the draw can be repeated.

- **150 kept**, stratified by arm (AI in industries, i.e. keyword | AI Watch) and
  platform. Each cell got 8 posts, and the rest went out in proportion to the
  cell's size. Each cell's population is in the table below. The figures here are
  **not reweighted**, so a total over cells is a total over this sample, not over
  the collection.
- **50 dropped**, by the drop reasons a person can judge from the text: no AI term
  (15), no industry term (15, keyword arm only), promo, sign-up ad, spam and
  hiring (5 each). Date and duplicate drops are mechanical and were left out.

anooj labelled each post blind, without seeing the code's labels: what it is,
whether it is selling something, its industry or function, whether it is
first-hand, and **whether a reader would want it**. The code's labels were joined
afterwards by id, read-only.

The re-judge is sound: rejudging the 200 rows under main's contract gave the
stored verdict on **200 of 200**.

## What iai-14 changes on these posts

Each row was re-judged under iai-14's contract (the 251 removed AI terms, the
new `generic_ai_only` flag).

- **Removed terms:** 1 of the 150 kept posts is now dropped as `no_ai_term`.
  anooj labelled it "not about using AI" and not wanted.
- **`generic_ai_only`:** it flags 24 of the 149 posts still kept.

  | | posts | a reader wants |
  | --- | ---: | ---: |
  | flagged | 24 | 8 (33%) |
  | not flagged | 125 | 56 (45%) |

  It separates wanted from unwanted posts weakly, so it stays a flag and is
  never a drop (rule 8). It also does not measure "no industry": of the 13 kept
  posts anooj filed under "General AI (no industry)", it flags 2.
- **Community trends** (`contract/community_trends.yaml`, `show`): the show rule
  passes 10 pool posts today, using the stored flags, and a reader wants 6 of
  them. `generic_ai_only` would hide **none** of those 10.

## The collection as it stands (iai-13), for the next changes

Wanted kept posts, by arm and platform (sample counts, unweighted):

| arm | platform | population, 7 days | wanted / sampled |
| --- | --- | ---: | ---: |
| AI in industries | x | 20,202 | 20 / 46 |
| AI in industries | bluesky | 3,841 | 4 / 16 |
| AI in industries | github | 1,057 | 0 / 10 |
| AI in industries | reddit | 903 | 4 / 9 |
| AI in industries | devto | 559 | 6 / 9 |
| AI in industries | hackernews | 105 | 7 / 8 |
| AI Watch | reddit | 4,275 | 10 / 16 |
| AI Watch | x | 1,174 | 6 / 11 |
| AI Watch | instagram | 762 | 0 / 9 |
| AI Watch | hackernews | 274 | 5 / 8 |
| AI Watch | bluesky | 42 | 2 / 8 |

- Of the 150 kept posts, anooj marked 43 as selling something.
- **Dropped posts a reader wants**, by stored drop reason:
  - `no_domain_term`: 6 of 15. Three of the six are Security & IT posts from
    dev.to, so that domain's terms may be missing dev.to's vocabulary.
  - `spam`: 1 of 5.
  - `no_ai_term`, `promo`, `signup_ad` and `hiring`: 0 (of 15, 5, 5 and 5).
- On 2026-12-04 the `no_domain_term` population was 8,211 in 7 days. Six of
  fifteen is too few to scale up to it; it is the next thing to measure.
