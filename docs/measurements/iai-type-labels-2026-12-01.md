# Content types re-cut against 300 hand-labelled posts (iai-13, 2026-12-01)

*Labels by anooj, 2026-12-01. Script and output beside this file
(`iai-type-labels-2026-12-01.py`, `.out.txt`). Counts only; the pools carry Reddit
and X text and stay private in `~/.claude/mib-collection/`.*

## Why

The community trends page shows a post only when its code type is how-to, use case,
tool or product, research or news. Hand-labelling that page's show rule
(`community-trends-show-rule-2026-12-01.md`, PR #703) found the code's type matched
the person's on **38 of 100** shown posts, and that of 200 posts typed `discussion`,
only 73 were discussion: 48 were not about using AI and the rest were other types,
real news most often. The 29 Nov collection proposal (step 2) planned to widen the
how-to patterns; this measurement says how-to already over-fires.

## The population and the split

| pool | drawn from | n |
|---|---|---|
| shown | kept posts the trends show rule passed on 2026-12-01, stratified by agent and platform | 100 |
| discussion | kept posts typed `discussion` under iai-9 (the 29 Nov proposal's step-1 pool) | 200 |

Neither pool is a random sample of all kept posts: one was drawn from either side of
the type gate. So the figures below compare **before and after on the same 300
posts**; they are not a rate for the collection.

**Split by `sha1(id)`**: 131 posts (TUNE) were read while writing the patterns, 169
(CHECK) were never read and are only scored. Only the CHECK figures are evidence: on
TUNE the new patterns were fitted to what was read.

## Results

| contract | half | type agrees with the person | typed showable, and wanted | recall of wanted posts |
|---|---|---|---|---|
| iai-12 (main) | CHECK, 169 | 85 (50%) | 65, 37 wanted (57%) | 37 of 59 (63%) |
| **iai-13** | **CHECK, 169** | **89 (53%)** | **61, 37 wanted (61%)** | **37 of 59 (63%)** |
| iai-12 | TUNE, 131 | 74 (56%) | 35, 20 wanted (57%) | 20 of 40 (50%) |
| iai-13 | TUNE, 131 | 81 (62%) | 39, 26 wanted (67%) | 26 of 40 (65%) |

**On the posts not read, the gain is small:** 4 fewer posts typed showable, all
four unwanted (precision 57% -> 61%), recall unchanged, type agreement 50% -> 53%.
At n = 169 that is within sampling noise. The TUNE half's larger gain is the fit,
not the effect.

## What changed, and how each new pattern was checked

Each new or narrowed pattern was read on the WHOLE collection, not the pool: three
hits per pattern (our matcher habit: a known match, a known miss, then read). Two
candidate patterns were dropped on that reading:

| change | read on the collection |
|---|---|
| "how to" not inside a question, nor after "about" / "know" / "out" | questions became discussion as intended |
| ...but "how to ...? 1. ..." (a question answered with steps) stays how-to | added after a real how-to was lost to the question rule |
| "course" not in "of course" | |
| a post OPENING on "N tips/metrics/mistakes/rules/lessons..." | anywhere, it caught "reported 3 rules passing"; start-only kept |
| news: acquires / acquired / acquisition of / is bidding / moves to replace | 3 of 3 news |
| news: "raised $N", "rolling out", "week in AI", `#news` | 3 of 3 each |
| tool: "is out" (end of sentence or "now"/"today"), "now live", "now available", "download the model", "MIT / Apache licensed" | "are out for a walk" matched the loose form; narrowed |
| **dropped**: news "hires / hired" | 0 of 3: the noun ("three new hires") or a job post |
| **dropped**: news "to replace X with" | 0 of 3: opinion ("replace yourself with AI") |
| **dropped**: tool "try it" | mixed: a prompt tip, an advert |

News and tool additions count only where the sentence names an AI term (the
contract's `sentence` group), as the use-case patterns already do.

**Known limit:** a post that both asks a question and names a course is still a
how-to through "course" (the CampusX post in the TUNE half). Left alone: "course"
is a real how-to signal far more often than not.

## Reach on the collection (shared DB, kept posts with text, read 2026-12-01)

- **AI Watch: 142 of 5,620 change type**, mostly how-to -> discussion (92).
- **AI in industries: 572 of 31,732**, mostly how-to -> discussion (288) and
  discussion -> news (131).

A type is a label, never a drop, so no post leaves any count. On the community trends
page a post that becomes `discussion` stops being shown and stays counted.

## What it means

- Type patterns are a small lever. Most of what readers did not want is posts no
  type pattern can separate: opinions and questions that name AI, and posts not
  about using AI that were kept. That is a filter and collection question (the 29
  Nov proposal's steps 3-6), not a typing one.
- Not done here: the trends page's X re-check (contract/community_trends.yaml) is
  triggered by the first observer run under iai-13 - 40 fresh unlabelled AI Watch
  X posts. This change ships in the same PR as that page (#703).
