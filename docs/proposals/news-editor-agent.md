# Proposal: an editor-in-chief agent for the News page

**Proposed 2026-11-30 by anooj, on feat/data-representation. Not built.**
It needs Parvathi's review because it adds a model caller (CLAUDE.md rule 2).

## What anooj asked for

> "If we need an agent (not running scheduled now) we can use that agent to go
> through all the data, act like an editor in chief and select data and
> represent it in the news section… other data from real people, opinions…
> they can be clubbed, maybe like a discussion or 2 opposite views of a same
> thing."

## What exists today (code only, no model)

`judge/news_stories.py` builds the page by itself:

- groups headlines into stories by shared rare words;
- attaches community posts by shared phrases;
- puts one working report and one problems report side by side from the evidence feed.

It is measured and safe. It is also mechanical:

- It cannot tell that two differently worded headlines are the same event.
- It cannot see that a Reddit thread *argues with* an X post.
- It picks a "working" and a "problems" report by recency, not by whether
  they actually disagree about the same thing.

That gap is the job anooj describes.

## The rule this has to fit

Rule 2: **an LLM may propose, it may never decide.** Choosing what reaches a
public page is a decision. So the agent produces a *proposed edition*, code
checks it, and **a person approves it** before any reader sees it. This is the
pattern the blog generator and the content workspace writer already follow.

## The shape

1. **Export:** `scripts/news_edition.py export`. A material pack for one
   edition, written to a local file and never committed. It holds:
   - the code-grouped stories, with ids;
   - candidate community posts per story: ids, plus their text for the
     editor to read;
   - evidence-feed reports per model, with ids and paraphrases.
2. **Edit:** run by a person, in Claude Code first, as the blogs are
   (`blogs-written-by-claude-code`). No API key and no schedule. The editor
   writes `edition.json` **by id only**:
   - `stories`: an ordered list of story keys; `merge` lists stories that are one event;
   - `attach`: community post ids per story, and `detach` for posts the matcher got wrong;
   - `debates`: pairs of post or report ids that take opposite sides of one
     question, each pair with a short **label** (the only prose);
   - `lead`: the story to open with.
3. **Ingest:** `scripts/news_edition.py ingest`. Code checks every id
   against the database, refuses Reddit or X text anywhere, checks each debate
   pair's two polarities really differ, and runs the feed's checks
   (`judge/feed/checks.py`) on each label: no copied runs, numbers present in
   the sources, no handles. A failing edition is stored `refused` with its
   reasons and never corrected.
4. **Approve:** Admin → News edition. A person reads it, approves it or
   sends it back. Only an approved edition reaches `/ai-news`. Without one, the
   page shows the code-built view it shows today, and says so.

Spend: none while Claude Code writes editions. If an API model is chosen
later, its calls go to `spend_ledger` (the content workspace condition, #640).

## What it needs that does not exist

- A `news_edition` table (proposed / refused / approved, the edition JSON,
  check results, who approved it and when). That means a migration, so the PR
  must say who runs it, and when.
- An Admin panel to read and approve an edition.
- A rule-2 entry in CLAUDE.md for this caller.

## Open for review

- Is a one-line label per debate acceptable prose, or should debates carry
  no words at all (only "Two views")?
- How often should an edition be made: daily, or only on days with a big story?
