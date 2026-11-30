# News story grouping and community matching: measured 2026-11-29

For `judge/news_stories.py` (the public News page, `/ai-news`). Read-only
against the shared database. Everything below was **read by hand**. These are
judgements on samples, not a labelled set, and they say so.

No post text is quoted here. Posts from Reddit and X may appear publicly only as
official embeds (`contract/publication.yaml`), so the examples are paraphrased.

## 1. Grouping headlines into stories

**Population:** 573 `news_item` headlines dated in the 14 days to 2026-11-29
(25 feeds). Word rarity was counted over all ~4,400 stored headlines.

| Version | Multi-source groups | Read as one event | Failure seen |
|---|---|---|---|
| A: any-pair union (single link), 72 h | 45 | not counted: chaining was visible at once | one group held a GPU-compiler post, a streaming deal and an AI shopping story, joined through "brings", "year" and "Black Friday" |
| B: lead-anchored, 48 h | 32 | about 22 | person names ("Sam Altman", "Satya Nadella") pulled unrelated interviews together; phrases like "another story" joined unrelated pieces |
| C: B, with a run of shared words counted once | **22** | **about 19** | an "Opus 5.5 comparisons" pair; a model-topic pair (a newsletter issue and a blog post on the same model); one borderline pair (US chip rules / Nvidia China sales) |

C shipped. It groups less than it could: the four Google Maps itinerary stories
came out as two groups of 2, and some single-source follow-ups stay apart. A
missed group costs the reader one extra card. A wrong one costs a misleading
story.

## 2. Matching AI Watch / AI in Industries posts to a story

**Population:** kept `iai_item` posts with their text still held. First rounds:
13,411 posts (16 days). Final rounds: 20,713 posts (7-day window plus a
24-hour lead-in), after the labelling backlog cleared.

| Round | Rule | What reading showed |
|---|---|---|
| 1 | shared title words, any rarity | about half wrong: words common in posts ("daily", "limits", "signal", "layers") matched noise |
| 2 | words must also be rare in posts | precise but almost nothing matched: only Shirudo on words |
| 3 | plus rare word *pairs* ("claude ship", "tidal ban") | about 9 in 10 right on the ~16 read, but "Sam Altman" still matched as a pair |
| 4 | pairs must be rare across stored headlines too | Altman fixed; Claude Ship missed because its lead headline lacks the pair |
| 5 | rarity counted outside each story's own days | recall back, precision gone: about 1 in 5 right for Claude Ship ("pull requests" let in), and a Black Friday deal headline matched 223 posts |
| 6 | strong/loose tiers, single headlines included | single-headline "strong" matches mostly wrong: a quantum-computing headline matched generic AI-agent posts, a release note matched job ads on its date |
| **7 (shipped)** | word tiers only for stories carried by **2+ headlines**; strong = two shared pairs, or a pair plus another rare word | **all 21 strong-tier posts read; about 20 about their story** (6 stories: Shirudo, the Tidal AI-music ban, Claude Ship, the NYT Photoshop warning, GLM-5.4, the Character.AI chats case) |

So the page:

- **shows** only the strong tier, under the publication rules;
- **counts, never shows**, the loose tier ("N more posts share some of its
  words"). In round 6 roughly two in three loose matches were right, which is
  too few to put an embed under a story;
- **counts separately** posts naming the story's one tracked model
  ("people discussing the model that week", not the event);
- **attempts no word match** for a story only one headline carried, and says
  so. No rule tried found those posts without finding noise.

## What this does not establish

- No recall figure. Nobody counted the posts that *should* have matched.
- The precision figures come from **one week** of posts, and that week was
  dominated by a few big events. A quiet week may behave differently.
- Grouping was read on one fortnight only.

Re-run by reading the strong tier and the multi-source groups again after
any change to the thresholds in `contract/news_sources.yaml` `stories`.
