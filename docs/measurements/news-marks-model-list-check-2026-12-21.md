# How often is a News story's model list right? (2026-12-21)

Site review phase 6, part D, step 1. #798 decided news marks on a model's
weekly line, on one condition: first check how often a story's model list is
right. This is that check.

## Population

Every story `judge.news_stories.full_view` built on 2026-12-21 from the shared
database (read-only): **1,253 stories over 30 days (21 Nov to 21 Dec 2026), 99
of them with at least one model, 159 story-model pairs over 60 models.** Every
pair was read; none was sampled, so no step of ours chose which pairs were
checked. A story's list is code's: the union of the models each of its
headlines names in its title or brief (`headline_models`, `max_models` cap).

Read by hand by one person, from each headline's text and the exact span the
matcher hit (`news.mentioned_models`, re-run per pair: a hit was found for all
159). Verdicts and a note per pair: `news-marks-model-list-check-2026-12-21.tsv`.
Recount: `news-marks-model-list-check-2026-12-21.py` (output beside it).

## Result

| verdict | pairs |
| --- | --- |
| **subject**: the story is about this model (its release, a test of it, a comparison it is part of, a change to it) | 75 |
| **mention**: the right model, named, but the story is about something else | 83 |
| **wrong**: the name points to a different model | 1 |
| all | 159 |

**The name match is right: 158 of 159.** The one miss is a newsletter's
"Transcribe 1", meaning Google's model, matched to another maker's model of
that name.

**The list is not a list of stories ABOUT the model: 75 of 159.** The 83
mentions are a tool someone built with the model, release notes adding
support, a customer story, a line in a comparison or a price table. A mark
reading "news about this model" would be wrong on more than half the pairs.

### Where the model is named

| named in | subject | mention | wrong | all |
| --- | --- | --- | --- | --- |
| some headline's **title** | **59** | 3 | 0 | 62 |
| a brief only | 16 | 80 | 1 | 97 |

A model named in a title is the story's subject in 59 of 62 pairs. Named only
in a brief, it is the subject in 16 of 97.

⚠ **This split was looked for AFTER the verdicts were written, on the same
159 pairs.** It is a lead, not a measurement of a rule: a title-only rule has
not been checked on stories it was not chosen from (rule 8). Marking only
title-named pairs would have missed 16 of the 75 subjects here (21%), among
them comparison articles that name a second model only in their brief.

## Not checked

- Whether a story's headlines belong together (grouping): two stories here
  carry a headline that is about something else, which moves models between
  stories. Grouping was measured on its own in
  `news-story-grouping-2026-11-29.md`.
- Models a story is about that the matcher does not name (a name the registry
  does not hold, or a family name such as "Gemini 4"): this check reads only
  the pairs code produced, so it measures precision, not recall.
