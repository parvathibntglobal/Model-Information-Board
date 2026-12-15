# Stage 7 (Jev 1.14's "kind of post") on the collection pool, 2026-12-09

A record, taken 2026-12-09 on `feat/iai-watch-quality-filters` (pipeline iai-17).
Counts only: the pool and its labels hold post text and stay outside the repo.

## What was measured, on what

- **The pool:** the 2026-12-04 collection pool (`iai-collection-pool-2026-12-04.md`):
  200 posts drawn from the staging database, stratified by arm and platform, labelled
  blind by anooj. 60 are AI Watch, 140 the keyword arm (AI in industries). 71 wanted.
- **Code:** the branch's rules (iai-17) re-run on each post's text from the labelling
  sheet. Only what the sheet holds: no engagement, author, media or domain hints, so
  collection-wide flags (heavy poster, clusters) do not fire, and the 5 posts dropped
  `outside_window` are a date artefact of the sheet, not a finding.
- **Jev:** `typesafe/jev-1.14` on OpenRouter's Decisions endpoint, one `choice`
  question with `kind_read.kinds` exactly as in the contract, the post's text only.
  200 calls, all answered, $0.0062 as OpenRouter reported (~740 input tokens a call).
  The kinds were written before any answer was read; nothing was tuned on this pool.
- **Hand types mapped to kinds:** promotion or ad -> selling; tool or product launch
  and tool review -> tool_or_product; opinion or discussion -> opinion; not about
  using AI -> not_about_ai. "Spam or junk" (5) has no kind and is left out of
  agreement figures.

## Type: Jev against the hand type

| | all 200 | AI Watch 60 |
| --- | ---: | ---: |
| Jev agrees (spam/junk left out) | 134 of 195 | 43 of 60 |
| on code-kept posts: Jev | 98 of 144 | 36 of 52 |
| on code-kept posts: code's type | 51 of 144 | 19 of 52 |

By Jev's confidence (all 195): 0.9+ 68 of 78; 0.7-0.9 38 of 50; 0.5-0.7 14 of 32;
under 0.5 14 of 35.

| kind | Jev found, of hand-typed | Jev's calls that were right |
| --- | ---: | ---: |
| selling | 14 of 24 | 14 of 22 |
| not_about_ai | 22 of 39 | 22 of 30 |
| question | 11 of 11 | 11 of 18 |

Of the 62 posts hand-marked "selling something? yes" (any type), Jev said selling on
21. Its commonest misses: not about AI -> selling (5), opinion -> question (5),
selling -> tool or product (4), not about AI -> tool or product (4).

## What a page would list (wanted / listed)

| | all 200 | AI Watch 60 |
| --- | ---: | ---: |
| code kept | 63 / 145 (43%) | 23 / 52 (44%) |
| code kept + show bar | 43 / 71 (61%) | 20 / 31 (65%) |
| code kept, Jev not selling / not about AI | 59 / 116 (51%) | 21 / 39 (54%) |
| ... and not question | 55 / 101 (54%) | 18 / 30 (60%) |
| code kept + show bar + Jev not selling / not about AI | 40 / 60 (67%) | 18 / 25 (72%) |

Jev's "selling" and "not about AI" on code-kept posts: 29 posts, 4 wanted (2 of 13 on
AI Watch). The 4: two at confidence under 0.6, two at 0.63-0.66.

## Code's drops on the same posts

No AI term 17 dropped, 0 wanted; promo 5, 0; sign-up ad 5, 0; hiring 3, 0; spam 4, 1;
non-English 1, 0; no industry term (keyword arm only) 15, 6.

## What this does and does not show

- Jev types posts far closer to a person than code does (98 against 51 of 144 kept).
- As a filter it is modest: hiding its two junk kinds lifts the wanted share from
  43% to 51% and loses 4 wanted posts of 63. Over the show bar it adds 61% -> 67%.
- One pool of 200, 60 of them AI Watch; in sample for nothing, but small. It misses
  selling more than it should (14 of 24). So stage 7 stays in shadow: the next step is
  the first runs' answers on a fresh blind pool, and the show bar refitted on kinds.
