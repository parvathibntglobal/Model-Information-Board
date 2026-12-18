# The nightly runs: once each, in order

GitHub's `schedule` trigger starts our workflows 3 to 10 hours late (measured 2026-11-13; `contract/nightly_guard.yaml` has the figures). Running late, the agent and model fetches used to run at the same time on one daily extraction budget, and past UTC midnight.

There is no timer outside GitHub: anooj decided against one for now on 2026-11-13. So the crons are set early to absorb the delay, and the runs follow each other.

**Since 2026-12-14 the runs form one chain** (anooj: the agent fetch runs daily again, after being started by hand only from 2026-11-25). The model fetch's cron is the only trigger; each finish starts the next run, and nothing later in the chain starts anything earlier, so it cannot loop:

```
model fetch (cron 04:00 UTC)  ->  agent fetch  ->  AI Watch run
                              ->  evidence feed
```

| Workflow | Starts |
|---|---|
| Model fetch | Its cron, 04:00 UTC. With GitHub's delay it started 14:19–20:14 UTC and ran about 5 hours (7 runs, 2026-12-07 to 2026-12-13). |
| Agent fetch | When a nightly model run finishes. No cron. The 14 agents took 15–100 minutes a night (7 runs, 2026-11-18 to 2026-11-24). |
| AI Watch | When a nightly agent run finishes. Its 17:00 UTC cron is a backup, and it stands down while a model or agent run is going. |
| Evidence feed | When the model fetch finishes, as before. |
| Topic harvest | Cron 19:00 UTC, independent. |

The model fetch's job stops by 355 minutes, so even a start 10 hours late ends inside the UTC day the extraction cap counts. The agent fetch then mostly spends from the next UTC day's cap, before that day's model fetch, at most `run.run_spend_ceiling_usd` a run (`contract/tracked_agents.yaml`).

## The guard

`python scripts/nightly_guard.py --workflow <file>` is the first job (`guard`) of each of the four workflows, and the main job runs only when it says so. A `schedule` start, or a chained `workflow_run` start, ends without doing anything when:

- **it is a chained start and the run that finished wasn't the night's real run.** A test started by hand, or a late schedule run that stood down, starts nothing.
- **a workflow it waits for is still running.** The AI Watch run's backup cron run stands down while a model or agent run is going; the chain starts it after them.
  - **A run that never started is not waited for.** A run that is `queued`, has no job at all, and was created more than `stale_queued_hours` ago (24, in `contract/nightly_guard.yaml`) is passed over, and the guard's line names it ("passed over … run N … queued for H h with no job started"). This is from #505: run 47900492320 stayed queued from 7 Dec 2026, GitHub refused to cancel it, and the coding lane stood down behind it for 9 days.
- **it already did real work tonight.** For a schedule start, "tonight" begins at 04:00 UTC (the model cron), not "the last 12 hours". For a chained start, it begins when the run that finished was created, except for AI Watch (`chained_counts_from: window` in `contract/nightly_guard.yaml`), where it begins at 04:00 UTC too and only a run that succeeded counts. So AI Watch does real work at most once a run day, however many chains reach it, and a failed run is still made up by the day's later chain or backup cron: on Wed 16 Dec 2026 a late Tuesday chain reached it at 07:13 and Wednesday's own chain at 23:13, and it ran twice.

A run you start by hand from the Actions tab is never stopped.

## Hand-started runs

- **With `slot` left empty, it's a test.** It runs, holds nothing off, and when it finishes it starts nothing (the agents do not follow a model test, and the AI Watch run does not follow an agent test).
- **With `slot` set to `nightly`, it stands in for the night's run.** Use this when a night's run failed. Its run name ends in "(nightly)", it counts as that night's run, and its finish starts the next workflow in the chain.
- **Its finish starts the next run even if that one already ran today.** A chained start counts from the creation of the run that finished, not from 04:00. So a model fetch rerun with `slot: nightly` starts a second agent run. An agent rerun starts AI Watch again only if no AI Watch run has succeeded since 04:00 that day; it stands down otherwise. Little is due on a second pass, so the cost is small; to rerun one link without the ones after it, leave `slot` empty. (Parvathi, #631 review, 2026-11-13, when the agents came first.)

## A run cancelled before it started

The agent fetch, the model fetch and the topic harvest all ask arXiv, whose terms allow one connection at a time, so they share one concurrency group (`arxiv-requests`) and run one after another. GitHub keeps only **one waiting run** per group: a newly queued run cancels the one already waiting. The cancelled run never starts, so its own summary never posts. It can go either way:

- a topic harvest waiting behind a fetch is cancelled when a fetch queues (for example the agent fetch a model fetch's finish starts), and that day has no topic harvest;
- a fetch waiting behind a long one is cancelled when the 19:00 topic harvest queues, and that **night** loses the whole fetch (blogs, forums, models or agents), not only its arXiv.

So the guard job of each of the three runs a step first, "Report runs cancelled before they started" (`scripts/queue_cancellations.py`). It posts to the model summary issue (`SCHEDULER_ISSUE`, #505) every run of the group from the last 7 days that ended cancelled with no job started, once each. The post says whether a later run of that workflow did its real work anyway (a cancelled duplicate), or did not (a lost night: rerun it with `slot: nightly`). If the run posting the report is itself a night's run of the same workflow, started after the cancelled one (most likely someone already rerunning with `slot: nightly`), the post names it as about to do that work, unless its guard stands it down; that run's guard job says which. (Parvathi, #722 follow-up, 2026-12-08.) GitHub does not say why a waiting run was cancelled, so a person cancelling a waiting run by hand looks the same. The step can never stop a run: if it fails, it shows as a warning and the guard runs as usual. (Parvathi, #722 review, 2026-12-07.)

## How to tell it's working

- Each run's first job, **guard**, says why it ran or why it stood down.
- The model fetch runs once a day from its `schedule`.
- The agent fetch runs once a day from `workflow_run`, right after a nightly model run; the AI Watch run follows it the same way.
- A model `schedule` run that finds the models already ran that day ends in about a minute, with its main job skipped.
- The model and agent fetches never show as running at the same time.
