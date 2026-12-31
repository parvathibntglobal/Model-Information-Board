# Grouping headlines on a rare pair of words (2026-12-31)

For `judge/news_stories.py` `group`. Follows
[news-story-grouping-2026-11-29.md](news-story-grouping-2026-11-29.md). Read-only
against the shared database; the groups were read by hand by one reader (Claude
Code), not a labelled set.

## Why

On 31 December the public News page showed one story carried by two or more
sources in 7 days, out of 129 headlines. Part of that is the holiday week. Part
is a miss: three outlets carried the Gemini code theft on 30 December and none of
their headlines were joined. "Gemini", "code" and "Google" are each in more than
100 stored headlines, so the rule saw at most one rare word in common
("stolen"), and it needs two. The two words side by side, "gemini code", are in 4.

Raising the rare-word limit in step with the growing store was tried first and
changed almost nothing, so it was dropped.

## The rule

A headline also joins a story when it shares with the story's first headline

- a pair of neighbouring non-stop words in at most `pair_title_max` stored
  headlines, **and**
- at least `pair_min_words` content words in all.

The second condition keeps a name from grouping on its own, which is what went
wrong with person names in November.

## What it changes

**Population:** 2,526 `news_item` headlines placed in the 60 days to 2026-12-31;
rarity counted over all 5,733 stored titles. Script:
`news-story-grouping-2026-12-31.py`, which runs the shipped `group` itself.

| `pair_title_max` | `pair_min_words` | Multi-source groups (75 without the rule) | New or changed |
|---|---|---|---|
| 3 | 3 | 103 | 31 |
| 6 | 3 | 109 | 39 |
| **10** | **3** | **110** | **42** |
| 15 | 3 | 112 | 45 |
| 10 | 2 | 148 | 90 |
| 10 | 4 | 85 | 13 |

All 42 new or changed groups at 10 and 3 were read:

- **35 are one event.** For example the Amazon office apps, the Muse Charm price,
  Gemini Titanium (5 headlines from 5 sources), and the theft.
- **2 are unclear**: two pieces on an OpenAI board member's warnings, and two on
  the aftermath of Jensen Huang's return.
- **5 are wrong**: "another story" (KubeCon and shopping agents); two separate
  stories after Huang's exit; "ranked by real cost" (clouds and coding agents);
  agents "their own" identities and phone numbers; "bot traffic" (Wikimedia and
  Cloudflare).

So about 35 of 42, against about 19 of 22 for the rule already shipped. Four of
the five wrong groups are also there at a limit of 3, so a stricter pair limit
loses mostly right groups.

## What this does not establish

- **The limits were chosen on the same 60 days they are reported on.** Read the
  groups again on January's headlines before trusting the 35 of 42.
- Rarity was counted over today's store, not the store as it was on each day.
- The 75 groups the old rule already makes were not read again.
- No recall figure. Of the three theft headlines, two now join. The third shares
  only "gemini" and "code" with the first, so it stays apart.

A wrong group still lists the words it was grouped on, and an approved edition can
split it.
