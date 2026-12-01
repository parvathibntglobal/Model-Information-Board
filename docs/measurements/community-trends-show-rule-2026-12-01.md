# The community trends page's show rule, measured (2026-12-01)

*Labelled by anooj on 2026-12-01; measured the same day on feat/community-trends.
Script: `community-trends-show-rule-2026-12-01.py`; output beside it (`.out.txt`).
Counts only. The pools carry Reddit and X text and stay private in
`~/.claude/mib-collection/`; only this summary is in the repo.*

*The person's labels are fixed; the CODE's labels (type, flags) are read from the
shared database when the script runs. The figures here are the recorded run of
2026-12-01, about 13:00 IST. A re-run the same afternoon, after a relabel, read
one hidden post without its `low_engagement` flag (77 -> 78 hidden only by type,
97 -> 96 flagged); every rate below was unchanged to the whole percent.*

## What was measured

The show rule (`contract/community_trends.yaml` `show`) decides which counted posts
the public trends page may show: a kept post on a platform a public page may carry, not
filed under Personal, with no review flag in `show.hide_flags`, typed by code as
how-to, use case, tool or product, research or news. It never changes a count.

Two pools, each answered with the same question, "would a reader of a public page
want it?", and the post's real type, by a person who did not see the code's type:

| pool | population it was drawn from | drawn |
|---|---|---|
| **shown** | kept posts the rule PASSED on 2026-12-01 (AI Watch 1,209; AI in industries 2,272) | 100, stratified by agent and platform, fixed seed 20261201 |
| **discussion** | kept posts the code typed `discussion` (iai-9, 2026-11-29), i.e. what the type gate HIDES | 200: X 100, Bluesky 50, Reddit 50, fixed seed (the 29 Nov collection proposal's step 1 pool) |

The shown pool's strata are NOT proportional to its population (AI Watch Reddit
40 of 916, X 20 of 195, Hacker News 10 of 98; AI in industries X 20 of 1,828,
Reddit 5 of 233, Hacker News 5 of 178), so its raw rate is a pool figure; the
AI Watch rate below is re-weighted to the 1,209 posts the page draws from.

## Results

**Precision of what is shown: 57 of 100 wanted** (95% Wilson interval 47-66%).

| stratum (shown pool) | wanted |
|---|---|
| AI Watch, Reddit | 27 of 40 |
| AI Watch, Hacker News | 7 of 10 |
| AI Watch, X | **6 of 20** |
| AI in industries, X | 11 of 20 |
| AI in industries, Hacker News | 5 of 5 |
| AI in industries, Reddit | 1 of 5 |

- **For the trends page itself (AI Watch only), weighted to its population: about
  745 of 1,209, 62%.** Without AI Watch's X posts it would be about 687 of 1,014,
  68%. Strata of 10-40 posts: read these as directions, not as fixed rates.
- **The type label is the weak point.** The code's type matched the person's in
  **38 of 100** shown posts - the same 38 whether the person's "not about using AI"
  and "tool review" labels are kept as their own (this script's `TYPE_MAP`) or
  folded into `discussion` and `tool_or_product` (the iai-13 script's; see
  `iai-type-labels-2026-12-01.md`, where the two mappings give different totals). The largest confusions: code `how_to` that were really
  discussion (11) or not about using AI (5); code `tool_or_product` that were
  discussion (7). The 21 shown posts that were really discussion were wanted 3
  times; the 8 not about using AI, never. Had those 29 been hidden, 54 of the 71
  left would have been wanted (76%) - an upper bound for better typing, not a
  figure any rule here achieves.

**What the type gate hides: 42 of 200 discussion-typed posts were wanted**
(95% interval 16-27%).

- Of the 77 hidden ONLY by their type (a platform we may show, no hide flag), 17
  were wanted (22%).
- The wanted ones were most often really **news (14 of 42)**, then discussion (8),
  how-to (7), tool or product (6), research (4), use case (3). News typed as
  discussion is the largest single miss.
- **The review flags did not separate wanted from unwanted in this pool:** flagged
  rows were wanted 23 of 97 times (24%), unflagged 19 of 103 (18%). This pool is
  discussion-typed posts only, so it says nothing yet about flags on posts the
  rule would otherwise show.

## What it means for the page

- The page's wording stays: shown posts are "posts that passed our filters", not
  "the relevant posts". About four in ten fail a reader's test.
- Nothing is counted differently: the rule only chooses what is shown (rule 8 is
  about drops; this is visibility, and the count is untouched either way).
- **Decided by anooj, 2026-12-01: AI Watch's X posts are held back from view**
  (`show.hide_platforms: [x]`). They still count. The page says X posts are held
  back on quality. **They come back on a measurement, not a date:** re-measured
  after the first observer run under iai-13 (the type-label fix, in the same PR,
  #703; `iai-type-labels-2026-12-01.md`) or on 2026-12-29, whichever is first,
  with a fresh unlabelled sample of 40 AI Watch X posts that pass the rest of the
  rule; shown again at 26 of 40 wanted (65%) or more. The contract file carries
  the same condition, so it cannot drift from this record.
