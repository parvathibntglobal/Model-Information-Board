# Thread Radar: architecture

Thread Radar finds public threads on Reddit and X that a Kite Pulse person
would want to read. It looks for two kinds:

- threads whose author has one of the problems Kite Pulse solves;
- busy conversations about working with AI coding agents, where the replies
  show those needs.

A person reads every thread it finds and decides what to do. It is separate
from the outreach engine (`../outreach/`): it imports none of its code, has no
database, and never replies or posts.

## Background

**2026-11-23, after the tech lead's review of the 20 Nov test**
(`var/outreach/similar-test-20261120.md`). Most of those threads matched a
keyword with no problem behind it.

**Later the same day, after the first full run.** That run kept 59 threads:

- 35 had no replies, and the most any had was 21.
- About half were off-topic: crypto and finance posts let in by "who owns"
  plus the word "ai".
- None looked like the thread the user named as ideal
  (x.com/trq212/status/2122438326431154210), which had 593 replies.

That thread is an open question, *"how to build a workspace where agents can
collaborate with you"*. The need shows in its replies: *"i want to jump into an
agent's work halfway through and change direction without starting over"*. Our
keywords matched neither the post nor that reply.

So the engine now:

- searches for the most-engaged posts, and on Reddit only inside AI-coding
  subreddits;
- reads the replies of busy threads;
- has a 14th topic, working with agents;
- asks the model to quote the reply that shows the need.

## Files

| File | What it holds |
|---|---|
| `config/reddit_keywords.yaml` | (`keywords.yaml` until 2026-11-26.) The topic list both platforms use: topics 1-13 are the problems in the team doc *Kite Pulse: Problems We Solve and Core Features*; 14 is "working with agents", which the doc does not list yet. Also Reddit's phrases for each topic, the AI-tool words some phrases need beside them, and what was removed and why |
| `config/engine.yaml` | Thread and call limits per platform, sort order, subreddits, reply reading, thread age, how close a phrase's words must be, API hosts, the model and its budget. No value has a default in code |
| `prompts/system.md` | What the model is told, including a description of the ideal thread. The topics are added from `reddit_keywords.yaml` at run time, so there is one list |
| `config/x_keywords.yaml` | X only: the phrases searched per topic (same topic keys as `reddit_keywords.yaml`) and the AI-tool words added to them |
| `config/kite_pulse_features.yaml` | X only: Kite Pulse's features and what it does not do, from the team doc; step 1 asks whether a post is about one |
| `prompts/x_system.md`, `x_step1_post.md`, `x_step2_conversation.md` | X only: the system prompt and each step's instructions. Features and problems are added from the config at run time |
| `engine.py` | Fetch, check, replies, sort, review file, logs |
| `x_flow.py` | The X flow (below) |
| `run.py` | The command a person runs |
| `../../../../tests/test_kp_thread_radar.py` | The code-only parts: matching, the ideal thread matching, checks, answer checks including the quote, reply parsing, order |
| `../../../../tests/test_kp_thread_radar_x.py` | The X flow with a fake X and a fake model: queries, prompts, answer checks, which posts get comments read, stopping |

## X has its own flow (second version, 2026-11-24)

The flow below is Reddit's, and was X's until 2026-11-24. X runs in
`x_flow.py`, one topic at a time. No keyword decides anything: keywords only
choose what X returns.

```
for each topic:
    search    each phrase of the topic, one search each; 30 days, replies
              allowed, no minimum (a builder-accounts search was removed
              the same day: it filled topics with vendor announcements)
    collect   new posts only (id and words not seen this run, any topic)
    step 1    model reads the POST: about a Kite Pulse feature? author has a
              problem? neither -> low, stop, no comments read
    comments  first 20 (1 X call); skipped when X reports 0 (then only an
              author with the problem goes on)
    step 2    model reads post + comments: does anyone have a problem?
              score 0-10, evidence = exact quote checked in code
      >= 8      picked; counts when its conversation was not counted before
      6-7 + the model says more comments would settle it
                up to 50 comments, step 2 again (at most 3 a run)
    stop      topic: 3 picked, 15 judged, 8 searches, or no search left
              run: 270 X calls, 210 judged, or $0.30 model spend
```

Code sets the fit from step 2's score (8+ high, 6-7 medium, under 6 low).
Tariq's thread (x.com/trq212/status/2122438326431154210), checked
2026-11-24: step 1 office, step 2 score 8 from the comment *"i want to jump
into an agent's work halfway through..."*. Every judged post is in
`review.json` with both steps' answers; every other post is in
`threads.jsonl` with the reason.

## The flow, start to finish (Reddit)

```
 1 LOAD      reddit_keywords.yaml + engine.yaml
                 │
 2 FETCH     Reddit search: TOP of the month, AI-coding subreddits only
             X search: Latest, at least 5 replies, last 30 days
             one search per phrase, in turns over the 14 topics;
             stop at 50 kept or the call cap
                 │
 3 CHECK     code only, per thread:
             duplicate? older than 30 days? phrase in the text, words close?
             AI-tool word present when the topic needs one?
                 │                         │
               kept                     dropped (reason logged)
                 │
 4 REPLIES   for kept threads with 10+ replies, busiest first (max 15 per
             platform): one more call reads the replies
                 │
 5 SORT      DeepSeek, one forced tool call per kept thread, shown the post
             and up to 20 replies
             → topic, kind, team or individual, fit, best reply (exact quote),
               reason
             code checks every field; the quote must be in a reply shown
                 │
 6 WRITE     review.md + review.csv, best fit first, every kept thread
                 │
 7 PERSON    reads each thread, ticks Useful / Not useful
```

### 1. Load

`run.py` reads both YAML files. A missing value stops the run with the file
and key named, before any call is made.

### 2. Fetch

**Reddit:** one search call per phrase. The query is the phrase plus
`(subreddit:ClaudeAI OR subreddit:ClaudeCode OR …)`, the ten subreddits in
`engine.yaml`. The sort is `TOP` with `time=month`, so the past month's
most-engaged posts come back, 25 per call, with title and body.

The phrases are taken in turns: phrase 1 of every topic, then phrase 2 of
every topic, and so on. That way all topics are searched before any topic gets
a second page.

The subreddit filter matters. Without it, TOP across all of Reddit kept piracy
and iPod threads for "retry loop". With it, 25 of 25 results for "keeps
retrying" came from those subreddits, and a 3-thread trial kept 3 relevant
threads from one call. Both were measured on 2026-11-23.

**X:** one search call per phrase, taken in the same turns as Reddit. The
query is the phrase, then the AI-tool words where the topic needs them, then
`lang:en -filter:retweets -filter:replies min_replies:5`, then `since:` the
date 30 days ago. The search type is `Latest`, 20 posts a call.

The X setup changed on 2026-11-23 after the second full run
(`20261123T102119Z`). That run sent one OR-ed query per topic, used `Top` and
had no date limit. X returned 520 tweets:

| What happened | Tweets |
|---|---|
| None of our phrases actually in the text | 293 |
| Duplicate | 125 |
| Older than 30 days | 70 |
| **Kept** | **32** |

Of the 32 kept, 26 were promotion, tools, tutorials, news or ads, and the model
picked 3. `Top` ranks engagement bait first. The OR-ed query also let a phrase
like "agents collaborate" be outranked inside a pool of thousands. That is why
the ideal thread was not found even though its topic was searched.

Each platform stops at whichever comes first:

- `max_threads` kept: 50 for each platform.
- `max_calls` search calls spent: 60 for each platform (one per phrase).
- The queue is empty.

The run log and `summary.json` record which of the three stopped it.

### 3. Check (code only, no model)

A thread is **kept** only if it passes all of these. Otherwise it is
**dropped**, and the reason is logged.

| Check | Rule | Why |
|---|---|---|
| Duplicate | Same thread id already seen this run | Search returns the same post for several phrases (562 of 1,500 Reddit posts in the first full run) |
| Too old | Older than `max_thread_age_days` (30) | A month-old thread is rarely still active |
| Phrase in text | Every word of one phrase is in the title or body, as whole words, in any order, within `phrase_window_extra_words` (2) extra words | Without the window, "claude code cost" matched any long post that had those three words anywhere |
| Context word | For topics marked `needs_context`, one AI-tool word (claude, cursor, agent, ai…) is also in the text | "new joiner asking around" alone is about anything |
| Over the limit | Thread would pass, but 50 are already kept | Keeps the run to the agreed size |

The check finds threads that mention a topic. It cannot tell whether the
thread is worth reading. That is step 5's job.

### 4. Replies

The kept threads with at least `replies.min_replies` (10) replies are taken
busiest first, up to `replies.max_fetches` (15) per platform. Each one gets
one more call:

- **Reddit** uses `/getPostComments`. It takes each top-level comment and its
  direct replies, and skips deleted and removed ones.
- **X** uses `/comments`. It takes only tweets in the thread's own
  conversation. The response also carries promoted tweets (fitness-app ads in
  the 2026-11-23 probe), and those are left out.

These calls come on top of `max_calls`. A thread whose replies were not read
says **not read** in the review file, which is different from "read, none
came back".

### 5. Sort (the model)

Each kept thread is sent to **DeepSeek V4.1 Flash** through OpenRouter. The
model is set in `engine.yaml`. Each call carries:

- the system prompt plus the 14 topics;
- the platform's reply count;
- the post's text (up to 3,000 characters) between `<<<THREAD` markers;
- up to 20 replies, each cut to 280 characters, between `<<<REPLIES` markers.

**The prompt describes what the person wants:**

1. Someone who has a listed problem now and asks or complains about it.
2. A busy conversation about working with AI coding agents, where the author
   or the repliers state a need. The ideal thread is described in the prompt
   in general terms.

It also lists what the person does not want:

- people showing their own tool,
- tutorials,
- news,
- benchmarks,
- promos,
- AI as a business, finance, crypto, policy or society topic.

**The answer** comes through one forced tool, `sort_thread`:

| Field | Values |
|---|---|
| `problem` | one of the 14 topic keys, or `none` |
| `author_has_problem` | yes / no / unclear (for a conversation: do the author or repliers have the need) |
| `thread_kind` | asking_for_help, complaint, discussion, showing_own_tool, guide_or_tutorial, news_or_release, benchmark_or_experiment, other |
| `who` | team / individual / unclear |
| `kite_pulse_fit` | high / medium / low. High means (a) a listed problem now, asking; or (b) a busy discussion about working with agents where people state a need |
| `best_reply` | an exact copy of part of the one reply that best shows the need, at most 30 words, or "" |
| `reason` | at most 30 words |

**Code checks every answer.** An answer is marked `invalid` and the thread
stays in the list (in its own group) when:

- a value is not in its list,
- the reason is empty or longer than 30 words,
- the fit is not low but the problem is `none`,
- the fit is not low but the kind is showing_own_tool, guide_or_tutorial,
  news_or_release or benchmark_or_experiment,
- **`best_reply` is not an exact part of a reply the model was shown**
  (whitespace folded), is longer than 30 words, or is given when no replies
  were shown.

Nothing is corrected. The quote check works because the model proposes the
quote and code checks it, which is how CLAUDE.md rule 1 works on the board.

**Tested on the ideal thread (2026-11-23, one call, $0.0016).** The model
answered with:

- working-with-agents,
- discussion,
- fit **high**,
- best reply *"i want to jump into an agent's work halfway through and change
  direction without starting over"*.

The quote passed the check.

**The model only orders the list. It hides nothing.** A thread it rates low
is still in the review file. This follows CLAUDE.md rule 2 ("an LLM may
propose, it may never decide") and rule 8: the model's accuracy has not been
measured yet, so it ranks threads and filters none.

**Cost and limits:**

- Reasoning is switched off. With reasoning on, a 300-token cap cut off 2 of
  6 answers.
- Spend is OpenRouter's reported cost per call.
  - First full run, 59 threads, no replies: $0.0185.
  - With replies, a call is about $0.0003 to $0.0011 (6-thread trial,
    2026-11-23).
- The run stops calling the model when spend reaches `run_budget_usd`
  ($0.15). It also stops when a call reports no cost, because an unpriced call
  is not free. Threads not yet sorted stay in the list under "Not sorted".

### 6. Write

Every run writes to its own folder, `var/thread-radar/<UTC stamp>/` (git
ignores `var/`):

| File | For whom | What |
|---|---|---|
| `review.md` | The person | Every kept thread: link, date, replies reported and read, which phrase matched, the model's answer, reason and quoted reply, the first 500 characters, and two tick boxes |
| `review.csv` | The person | The same list, with empty `person_verdict` and `person_note` columns |
| `summary.json` | Anyone | Limits, search and reply calls, posts read, kept and dropped counts with reasons, quota left, model spend, why each step stopped |
| `threads.jsonl` | Debugging | Every thread seen, kept **and** dropped, with its replies, drop reason or model answer |
| `run.log` | Debugging | One timestamped line per step: each call, each keep or drop, each reply fetch, each model answer |
| `events.jsonl` | Debugging | The same steps as JSON with every field: the full system prompt, each message sent to the model, each raw answer, tokens, cost |
| `raw/NNN-<platform>[-replies]-NN-<hash>.json` | Debugging | Every API response body exactly as received |

The order in `review.md` is stated at the top of the file in words:

1. Groups, in this order: fit high, fit medium, fit low, answer failed its
   checks, not sorted.
2. Within a group, team threads come before threads from one person.
3. Then posts up to `long_post_chars` (1,000) characters before longer ones.
   In the second full run, the 3 X picks averaged 136 characters and the 29
   low ones averaged 1,596. Long X posts were mostly marketing. That is only 3
   picks, so this is a lead being tested, not a measurement. Nothing is
   dropped.
4. Then most replies. An unknown reply count sorts after every known one, not
   as zero.
5. Then newest first.

The prompt also describes promotion dressed as a post: shouting headlines,
numbered tool lists, "free" offers, giveaways. It tells the model these are
always low.

### 7. Person check

A person opens `review.md` and reads each thread at its link. They tick
**Useful** or **Not useful**. Writing the same verdict into `review.csv` turns
the run into a labelled set, which is how the keywords and the model get
measured.

## Running it

```
py -3.12 web/src/kitepulse/thread_radar/run.py                     # full run: 50 + 50
py -3.12 web/src/kitepulse/thread_radar/run.py --max-threads 3     # small trial
py -3.12 web/src/kitepulse/thread_radar/run.py --only x            # one platform
py -3.12 web/src/kitepulse/thread_radar/run.py --no-model          # fetch + check only
py -3.12 web/src/kitepulse/thread_radar/run.py --resort var/thread-radar/<stamp>
                                                                   # model only, no fetch
```

`--resort` re-runs only step 5 on an earlier run's kept threads, with their
replies. Use it to change the prompt or the model without spending fetch
calls.

**Calls a full run can make:**

| | Search calls | Reply calls | Most in total |
|---|---|---|---|
| Reddit | up to 60 | up to 15 | **75** |
| X | up to 60 | up to 15 | **75** |
| DeepSeek | | | up to 100, capped at $0.15 |

Keys come from `.env`:

- `RAPIDAPI_KEY` for Reddit. This is the board's shared quota.
- `X_RAPIDAPI_KEY` for X.
- `OPENROUTER_API_KEY` and `USER_AGENT` for the model.

The API hosts are in `engine.yaml`, because `.env` sets `RAPIDAPI_HOST` twice
and the X line wins.

## Open items

1. **Rule 2 record.** CLAUDE.md requires every model caller to be recorded
   there. Thread Radar is a new one, and the entry is not written yet.
2. **Spend is not in a database.** It is in each run's `summary.json` and
   `events.jsonl`. The per-run budget is the only cap; there is no daily cap.
3. **Not measured.** We do not yet know what share of kept threads a person
   finds useful, or how often the model's fit agrees with the person. A
   labelled `review.csv` gives both numbers.
4. **Topic 14 is not in the team doc.** Add "working with agents" to the doc's
   problem table, or rename it there, so the two lists stay one.
5. **The subreddit list is a choice, not a measurement.** Ten subreddits were
   picked as where AI-coding users post. A good thread in another subreddit is
   now never searched.
6. **Reply minimums drop quiet threads.** Reddit uses TOP and X uses
   `min_replies:5`, so a new question with 2 replies is not found. That is
   deliberate, because the ideal is a busy conversation.
8. **X refuses calls when they come too fast.** Two calls on 2026-11-23 got
   "Rate limit exceeded", even with gaps of several seconds. A refused search
   is logged and skipped, not retried. With 60 X calls per run this will
   happen more often.
7. **Terms.** Reddit runs through RapidAPI `reddit34` on the board's key. The
   open terms question in `../outreach/docs/ARCHITECTURE.md` (§5.1, decision 2)
   applies here too.
