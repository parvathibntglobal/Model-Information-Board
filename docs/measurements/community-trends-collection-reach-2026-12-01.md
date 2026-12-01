# How far one observer run reads each watched source (2026-12-01)

*Asked in Parvathi's #703 review (A and B). Script and output beside this file
(`community-trends-collection-reach-2026-12-01.py`, `.out.txt`). Counts and source
names only; read-only on the shared DB.*

## A. Does a run that covers day D read all of D, for every source?

**What was measured.** `iai_item.last_seen_at` is set whenever a run stores or
re-sees a post, so the posts with `last_seen_at` at or after the **latest** observer
run's start (2026-12-01 08:44 UTC, `iai-20261201T080846-7a9a19`) are exactly what
that run read. For each watched source: how far back its page reached (run start
minus the oldest post on it), and whether the page came back full. **Population:
one run.** Earlier runs cannot be measured this way, because every later sighting
overwrites `last_seen_at`; and a run at 08:44 UTC may reach further or less far
than the usual ~18:00 UTC run.

| platform | sources read | page came back full | full AND reached back < 24 h |
|---|---|---|---|
| Reddit | 43 | 43 (25 posts, `truncated: result-ceiling`) | **23** (shortest 4.8 h, median of all 43: 21 h) |
| Hacker News | 5 | 2 lists (30 posts; the run record carries no `truncated` note for HN) | **2**: Show HN 7.3 h, Ask HN 20.5 h |
| X | 15 | 0 (paged over the window with `since:`) | 0 |
| Bluesky | 8 | 0 | 0 (shortest 298 h) |
| Instagram | 108 | 0 | 0 |

A page that is not full returned everything the source posted in the window, however
recent its oldest post (an account that posted once this morning reads as "5 h back"
and is still read whole). Only a FULL page can stop before the day's start.

**So the answer is no, for the busiest sources.** 23 of 43 subreddits and the Show
HN and Ask HN lists are read as one newest page per run, and that page reached back
less than a day. Those 23 subreddits found **2,921 of the 5,655** kept watch-found
posts of the previous 7 days. For them a covered day's count is what one page per
run reached - a sample, not every post.

**What changed (#703):** the module docstring, the trends contract's `window`
comment and the page's "How this is counted" list say this in words; no figure
here is typed into the page (rule 11). Reading the busiest sources deeper (more
pages per run, or more runs a day) is a collection change, not part of #703.

## B. Did the runs cut off at the time limit read every source?

The observer runs of 26-29 Nov 2026 never reached `ok` (one `error`: "cancelled at
the job's 180-minute limit before labelling"; three left `running`). Measured the
same way for every observer run: the posts each run stored first that only watch
lists found, by platform, how many sources they came from, and their verdicts today.

| run (UTC) | status | Reddit sources | X sources | Bluesky | HN | Instagram |
|---|---|---|---|---|---|---|
| 11-26 17:30 | error | 43 | 15 | 3 | 6 | 26 |
| 11-27 17:25 | running | 42 | 15 | 4 | 4 | 104 |
| 11-28 18:19 | running | 42 | 13 | 5 | 5 | 82 |
| 11-29 14:18 | running | 41 | 13 | 2 | 5 | 45 |
| 11-30 18:55 | ok | 43 | 15 | 5 | 5 | 91 |
| 12-01 08:44 | ok | 43 | 15 | 3 | 4 | 50 |

- **Every cut-off run stored posts from all five watch platforms**, with source
  counts in the range the completed runs show. A source with no new post since the
  previous run shows no new post, so these are lower bounds, for every run alike.
- **None of the 12,060 watch-only posts first stored by an observer run is
  unlabelled today**: every one carries a verdict from a later relabel, so none is
  left out of the `verdict = 'kept'` counts for that reason.

So the cut-off runs count as observer runs: they read every platform before the
limit, and their posts were labelled.
