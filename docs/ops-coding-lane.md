# Ops note: the AI coding ecosystem lane (daily, since 2026-12-14)

What it is: a daily fetch of long-form posts about how AI coding tools are set up
(topic `agent_instructions`: CLAUDE.md, AGENTS.md, SKILL.md, hooks, subagents,
rules files) and, PROPOSED 2026-12-17, how teams work with them (topic
`team_ai_work`: AI code review, spec-driven development, AI-generated code,
onboarding, cost; Hacker News, dev.to and arXiv only), kept for Kite Pulse's
content. Each topic is its own run in the same job, with its own log and its own
part of the summary page. Rules and queries:
`contract/coding_lane.yaml`. Code: `collect/coding_lane/`, `scripts/run_coding_lane.py`.
No language model takes part (rule 2). No page shows it yet.

## What runs, and when

`.github/workflows/coding-lane.yml`, the last link of the nightly chain:

    model fetch -> agent fetch -> AI Watch run -> coding lane

- **Started by** the finish of "AI Watch" (`workflow_run`), and by a
  backup cron at 21:00 UTC for a day nothing chained. A hand start (Actions ->
  Coding lane -> Run workflow) always runs; `dry_run` is ticked by default.
- **Never beside** the model fetch, the agent fetch or the AI Watch run: all
  of them, and this lane, ask the RapidAPI Reddit plan (about 32 calls a minute).
  `contract/nightly_guard.yaml` lists all three under `waits_for`; the list form needs
  PR #750.
- **arXiv:** it joins the `arxiv-requests` concurrency group. GitHub keeps one waiting
  run per group, so a lane run waiting behind a long fetch can be cancelled when
  another queues; the guard job posts that to `SCHEDULER_ISSUE`
  (`scripts/queue_cancellations.py`). A hand start makes the day up.
- **Twice a day?** The AI Watch run sometimes runs twice. A second *real*
  harvest in one day starts a second lane run. It stays inside the contract's request
  caps and its writes are upserts by post id, so a post is stored once.
- **Time:** the job stops at 240 minutes. The estimate was about 80 minutes, from the
  caps (GitHub 2,100 requests at about 27 a minute) and the adapter's pacing. **One
  measured run, 2026-12-15** (run 49462159216, a hand-started dry run, all platforms):
  the fetch step took 23 minutes, with 343 GitHub requests of the 2,100 allowed. One
  run is not yet the figure to set the timeout from (#755): each run now prints
  `time per platform: ...` near the end of its log, inside the summary page's last 80
  lines (per topic since 2026-12-17), so the next runs give each platform's time.
- **Feeds harvested by hand:** the workflow's run (`--shared`) leaves out the feeds
  `contract/sources.yaml` marks `harvest: manual` (the `*.substack.com` ones: Substack
  refuses the runner), before any request, and names them in `coding_run.detail`, as
  `scripts/harvest_blogs.py --scheduled` does. Before this they were tried and refused
  on every run (16 errors in the 2026-12-15 dry run). A `--dsn` run by hand reads them.

  **WHO READS THEM FOR THE LANE'S COUNTS: NOBODY YET (2026-12-16, #770 review).** A
  `--dsn` run writes only to a database on localhost, and every `--shared` run leaves
  these feeds out, a hand-started one too (which feeds are left out follows `--shared`,
  not where the run happens). So no run puts them into the shared `coding_item`, and
  **the lane's counts on the shared database include no post from these 16 feeds**:
  "no posts from them" there means never read, not none written. Until a person is
  named here to run them by hand into the shared tables, and how often, that holds.

## Where it writes

The shared staging database, tables `coding_run` and `coding_item` only (migration
`contract/migrations/20261211T1500_coding_lane.sql`). The workflow sets
`ENVIRONMENT=staging` and `DATABASE_URL` from the secret `STAGING_DATABASE_URL`. The
script's `--shared` refuses unless `ENVIRONMENT` is exactly `staging` and
`judge/writeguard` passes; it never creates tables. On a developer machine, `--dsn
<local database>` still works and refuses any host that is not localhost.

Raw search pages stay on the runner (`remote=None`) and go when the run ends.
`coding_item` keeps each filed post's text with its line breaks, including Reddit and
X posts. **Retention:** each run, after it writes, deletes every post no run has seen
for `run.delete_unseen_after_days` days (contract/coding_lane.yaml, 60, confirmed by anooj 2026-12-14) and
records the count in `coding_run.detail`. Kite Pulse may read a stored post and link
to it, never quote or republish its body (the contract says so beside the setting).

A query a platform throttled past its retries is stored as `rate_limited` and named in
`coding_run.detail` as truncated, never as zero results. The workflow prints GitHub's
`GET /rate_limit` (core, search, graphql) before and after the fetch on the run's
summary page; **the first hand-started dry run after the merge is the measurement**,
read it before setting `CODING_LANE_ENABLED`, and put the figures in the contract in
place of the documented ones.

## The switch and what to set

| Name | Kind | What |
|---|---|---|
| `CODING_LANE_ENABLED` | repository variable | `1` turns the daily run on. Unset: the run says so and does nothing. |
| `STAGING_DATABASE_URL`, `RAPIDAPI_KEY`, `X_RAPIDAPI_KEY` | secrets | already set for the AI Watch run; same ones |
| `USER_AGENT`, `REDDIT_PROVIDER`, `SCRAPER_PROVIDER` | variables | already set; same ones |
| `SCHEDULER_ISSUE` | variable | already set; the cancelled-run report |

GitHub search uses the workflow's own `github.token`, as the AI Watch run does.

## A source that cannot be asked

A platform whose terms ruling has expired (X's did on 2026-12-07 until re-reviewed) or
whose key is missing is **skipped and recorded**: each of its queries is stored in
`coding_run.queries` as `skipped` with the reason, `coding_run.detail` names it
("x skipped (...)"), and the rest of the run goes on. A run in which no query
succeeded is stored as `error` and fails the workflow. Read the latest run with:

    SELECT id, status, detail, requests FROM coding_run ORDER BY started_at DESC LIMIT 5;

## The migration

Whoever merges the PR runs `python -m collect.cli db migrate` against the shared
database immediately after merge, and announces it the same day. Until then the run
stops before its first request and says the tables are missing. Check the ledger first
(`schema_migration`). Set `CODING_LANE_ENABLED=1` only after the migration.
