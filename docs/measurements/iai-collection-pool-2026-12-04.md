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

## Two figures over the whole collection (#718 review, point 2)

#718's description quoted two figures that were measured over the shared database, not
over the pool. Here they are with their populations and queries. Both were read
read-only on 2026-12-04 at about 12:28Z (`SET default_transaction_read_only = on`),
against the iai-13 labels written by run `iai-20261204T105139-4ac239`. Counts only: no
post text was read out.

### 1. What the X AI qualifier can reach: 72.7% with 4 names, 85.9% with 14

**The question.** Every keyword X query is clubbed with an OR group of AI names. A post
that names none of them cannot be found by that query. How much does each group reach?

**The population: 1,753 posts.** AI Watch's X posts, kept, first seen in the 30 days
before the read. Watched X accounts are read with NO qualifier, so these posts were not
already filtered by one, which is why they can answer the question:

```sql
SELECT ai_terms FROM iai_item
WHERE verdict = 'kept' AND platform = 'x'
  AND EXISTS (SELECT 1 FROM unnest(query_keys) k WHERE k LIKE 'watch:%')
  AND first_seen_at > now() - interval '30 days';
```

**"Reached"** means the post's stored `ai_terms` (case-folded, with `llms` counted as
`llm`) include a name in the group. That is a proxy: X's own search also matches
inside hashtags and its own way. The other platforms' kept posts (18,569, same window,
any arm) are shown for comparison. They are not the population the figure is about.

| Qualifier group | Characters | AI Watch X posts reached | Other platforms |
| --- | ---: | --- | --- |
| AI, ChatGPT, Claude, LLM (before iai-14) | 32 | **1,275 of 1,753 (72.7%)** | 16,433 of 18,569 (88.5%) |
| + Gemini, OpenAI, Anthropic, GPT | 72 | 1,441 of 1,753 (82.2%) | 16,972 of 18,569 (91.4%) |
| + agentic, Codex, Copilot, MCP, Grok, Cursor (iai-14) | 128 | **1,506 of 1,753 (85.9%)** | 17,283 of 18,569 (93.1%) |

**Since 2026-12-07 the 14th name is "Cursor AI", not bare Cursor** (review point 1).
Bare Cursor is not an AI term, so no stored `ai_terms` held it, and it reached nothing
in this measurement. "Cursor AI" is an AI term, so the shipped group reaches at least
85.9% by the same proxy. That was not re-measured.

### 2. What the term removal decides: about 75 of 50,703 kept posts

**The question.** iai-14 removes AI terms from three categories: textbook machine
learning, benchmark names and dated products. How many kept posts did those terms
alone keep?

**The population: 50,703 posts**, every post kept by the iai-13 rules and first seen in
the 30 days before the read. That is the same number the run kept in all:

```sql
SELECT platform, ai_terms FROM iai_item
WHERE verdict = 'kept' AND first_seen_at > now() - interval '30 days';
```

**How it was counted.** Every AI term in the contract was put into one category by
hand: core LLM era, product or tool, generic, dated product, textbook ML or benchmark.
A post was counted for a category when every AI term it names is in that category.

| Category | Terms | Used | Posts naming only this category |
| --- | ---: | ---: | ---: |
| textbook ML | 161 | 111 | 71 |
| benchmark | 45 | 21 | 2 |
| dated product | 51 | 23 | 2 |
| *(for comparison)* generic | 47 | 44 | 22,158 |

So the removal was estimated to decide **75 of 50,703 kept posts**: 71 + 2 + 2.

**That is an estimate, not an exact count**, for three reasons:
- **The measured categories held 257 terms, but 251 were removed.** Six LLM-era
  practice terms were kept: embeddings, few-shot, in-context learning, instruction
  tuning, RLHF and zero-shot. A post naming only those was counted among the 71 but
  is not dropped. So the 75 can be too high.
- **A post naming terms from two removed categories** (say, one textbook term and one
  benchmark) was counted in neither, yet it loses every AI term. So the 75 can be too
  low.
- **Since 2026-12-07, seven more are kept** (review point 5, anooj): PyTorch,
  TensorFlow, Keras, scikit-learn and OpenCV (textbook ML), Kaggle (textbook ML) and
  SWE-bench (benchmark). That lowers the effect again, by an amount not measured.

**The exact count** is the posts the relabel drops as `no_ai_term` that iai-13 kept.
It is counted on the shared database at the iai-14 relabel (#718's merge plan) and
replaces this estimate here.

**The pool check above is the measured one:** with all 251 terms removed, 1 of the
pool's 150 kept posts is dropped, and it was labelled not wanted. It was not re-run
after the seven names went back.
