# Model Information Board

A board of what engineers publicly report about AI model capabilities, and an
advisor that uses it to recommend cheaper models for specific sub-agent tasks.

- **Requirements and the build plan:** `BUILD-PLAN.md`
- **How the machinery works:** `docs/logic-and-workflow.md`

## Working agreement (lanes dropped 2026-08-28)

We no longer divide the repo into owned lanes. The `collect/` → `judge/`
data-flow architecture stays; the *ownership* rule around it is gone, because it
cost more than it saved - a signal measurement sat in a PR for two days before
it reached the person building a gate on top of it. This supersedes the
per-lane ownership language still in `collect/CLAUDE.md` and `judge/CLAUDE.md`.

- **Touch anything. Tell each other after, not before.** No routing a change
  through a proposal that then sits.
- **The AST lane-boundary test stays - for testing, not ownership.** Two
  implementations of one storage contract can only be byte-compared while
  neither imports the other, which is what the flattener equivalence check
  relies on. Keep the reason visible so nobody removes the test as a leftover.
- **`contract/` still gets two eyes.** That file is the agreement, not just
  code - a contract change is proposed and reviewed, never taken solo.
- **Measurements travel the day they are taken**, not via a PR body.
- **Say what you broke, not what you built.**
- **Shared-DB / staging writes are coordinated** - see Conventions.

The data still crosses the boundary exactly once, in one direction:

```
collect/  ---->  document + thread_context (carrying offset_map)  ---->  judge/
```

`collect/` fills those tables. `judge/` reads them. Nothing flows back.

## Non-negotiable rules

These are the rules a helpful refactor will otherwise quietly violate.

1. **No claim without a verbatim quote**, verified in code by exact substring
   match against the text the extractor was given. No quote, no claim. The
   verification is plain Python - never a model checking a model.

2. **Exactly two stages may call a language model**: `judge/extract/` and
   `judge/ask/` (task understanding only). No model participates in counting,
   weighting, gating, ranking, filtering or phrase assembly.

   **SCOPE, reworded 2026-12-21 (Parvathi's ruling of 2026-12-15, "rule 2 is only
   for the model fetch"; Anooj agreed on #760 with four conditions; PROPOSED with
   the feat/jev-decides PR, not in force until it merges).** This rule, rule 1's
   verbatim quote and the line "an LLM may propose, it may never decide" bind the
   MODEL FETCH and the evidence pipeline: what the board counts, weights, ranks and
   publishes as engineers' evidence about models. They do not bind a lane whose job
   is to select or sort posts for the team, where the team chose a model to decide.
   **Where a model decides by design, each under the conditions in its own entry
   below, and nowhere else:**
   - **Jev on AI Watch posts** (`typesafe/jev-1.14`): AI Watch's list leaves out a
     kept post it read as selling at 0.9 or more. Conditions: a
     person read every post it would hide in the shadow runs of 16 and 18 Dec (35
     of 35, all selling); the hidden posts stay counted and listed in Admin; the threshold is the contract's, with no default in code.
   - **The YouTube lane's selection** (SELECTED or SKIPPED per video; the sixth
     exception's entry): a gate that removes nothing, with an equal-chance sample
     of skips read by a person.
   - **The browser feeds' selection** (the fifth exception's entry): a post's
     status, which removes nothing and reaches no reader.
   - **Account discovery's account model** (its entry below, PROPOSED with
     #854): which accounts reach To review, from code's rating of the posts the
     model listed; a set-aside one rated `rated_list_min` or more stays where a
     person can verify it.
   A new caller is not covered by this paragraph: it needs its own entry, its own
   conditions and a review, as before. Everything above that bears on a reader's
   page (the blog, the evidence feed, the news editor, Our reports) still PROPOSES
   only, and a person approves it.

   **A third caller, recorded 2026-10-06 (#508, Parvathi; agreed by Anooj the
   same day):** the blog generator, `generate_sample_blogs.py`, writes DRAFTS a
   person must approve in Admin -> Blogs before any reader sees them. It
   proposes prose only; code checks every quote and figure against its sources
   and refuses the draft otherwise, and it decides nothing the board computes.
   Every call it makes is a `spend_ledger` row with stage `blog` (since
   2026-10-07), at OpenRouter's reported cost, and it is OUTSIDE the daily cap:
   `EXTRACTION_DAILY_BUDGET_USD` covers extraction and the Ask box only, so a
   blog run never spends the extraction budget. Admin -> API usage shows it by
   month; each Admin-started run is also summarised in `blog_generation_run`.

   **Its pictures, PROPOSED 2026-12-08 (anooj; for Parvathi's review with the
   PR adding them, not in force until it merges):** a post written in Claude
   Code may carry one generated picture, its cover (two until 2026-12-31, anooj;
   `blog_formats.yaml` `pictures`,
   FLUX 3 Image on OpenRouter's /images endpoint). The writer proposes each as
   a prompt; code refuses one whose words for what it shows carry a digit, a
   data or text word (chart, table, label, sign...), logo, brand, trademark,
   screenshot, or one of the listed AI vendors, models and platforms
   (`SCENE_REFUSED`), and only after every check passes does `--ingest` send
   it. Each picture also names its `anchor`, the phrase of its prompt that
   shows the post's own subject (a terminal, a server rack, a robot arm);
   code requires it in the prompt, and an anchor naming no word of
   `anchor_terms` is a recorded style line, never a refusal (rule 8: that
   list is unmeasured). Asked for by anooj on 2026-12-08 after the first 20
   pictures were all metaphors. **Not checked:** real people, any other brand, and what the picture
   actually shows; the style asks the model for none of the first two, which
   is a request, not a check, so all three are the approver's job. Each call
   is a `spend_ledger` row, stage `blog`, under the block's own
   `daily_budget_usd`, read from every machine's rows in that table. None is
   made after an unpriced call that day. The page labels each picture
   "AI-generated illustration", and a person sees it beside its post before
   approving. The picture decides nothing.

   **Or a real photograph, PROPOSED 2026-12-31 (anooj, when the image key ran
   out; for Parvathi's review, not in force until its PR merges):** the cover may
   name an Unsplash photo by id in place of a prompt, under the terms and code
   Analysis reports use (`judge/news_report_photos.py`): hotlinked, credited to
   its photographer and Unsplash wherever it shows, its use recorded. No model is
   called and nothing is spent.

   **A fourth recorded caller, PROPOSED 2026-10-23 (#558, for Parvathi's
   review; not in force until that PR merges): the evidence feed,
   `judge/feed/`, the first whose text reaches a page without a person reading
   each item.** A paraphrase restates one report and is stored only after code
   checks, and the code checks exactly this (`judge/feed/checks.py`): no run of
   consecutive words longer than `max_copied_words` shared with the source (a
   Chinese, Japanese or Korean character is one word); every number in digits
   appears exactly in the source, and a number from the model's name only right
   after the word it follows there; the number words two..ninety, hundred,
   thousand, million, billion, dozen and percent appear in the source; no URL,
   no bare domain but the vendor's own, no `@`/`u/`/`r/` handle, no
   reddit/subreddit/redditor/twitter/tweet/x.com; a bounded length. **Not
   checked:** other number words ("one", "half"), a shortened decimal whose short
   form is also in the source, a bare "X", a community named without `r/`, and
   faithfulness - which is why every item carries its source one click away and
   shows the extractor's polarity, never the paraphraser's. Its summaries keep
   the blog's guard: a person approves each one. Its calls are `spend_ledger`
   stage `feed`. Argument and measurements: `docs/proposals/evidence-feed.md`.
   (The quiz drafter, stage `quiz`, also calls a model and is not recorded
   here; that is its own change.)

   **Kite Pulse outreach's Shortlister, recorded 2026-11-09 (aloysiuspellissery;
   decided without a proposal, for Parvathi and Anooj to see here):**
   `web/src/kitepulse/outreach/shortlist.py` asks a model, by one forced tool
   call, which listed problem a public forum thread is about and how directly.
   That answer **orders** the outreach review list and does nothing else: code
   sets threads aside before the call, checks every field after it and stores
   a failing answer as invalid rather than correcting it, and no thread is
   hidden, dropped or posted on the model's word - a person reads each one and
   posts by hand. Its calls are rows in outreach's OWN database
   (`kp_outreach_spend`, step `shortlist`), not `spend_ledger`, under
   `OUTREACH_DAILY_BUDGET_USD`, outside the extraction budget. The prompt is in
   `web/src/kitepulse/outreach/prompts/shortlist/`. The Reply Writer (step
   `draft`) is not covered by this entry.

   **The content workspace's AI writer, PROPOSED 2026-11-19 (anooj; for
   Parvathi's review with the content-workspace PR, not in force until it
   merges):** `judge/content_workspace/writer.py` asks a model, by one forced
   tool call, for the text of an X or LinkedIn post, and that text is a
   PROPOSAL shown beside a person's draft in Admin -> Content workspace. Code
   checks every attempt and stores a failing one as `refused` with its
   reasons, never corrected: every number in digits must appear in the
   material the model was given, every URL or bare domain must be one of its
   links, and no handle may appear. A passing proposal reaches the draft only
   when a person uses it (the draft is then marked AI-assisted), and posting
   is always a person's act, by hand: the workspace posts nowhere. It decides
   nothing the board computes. **Not checked:** faithfulness beyond numbers and
   links; that is the person's job. Its calls are rows in `cw_writer_run`, a
   table in the board's database since #640, under `writer.daily_budget_usd` in
   `judge/content_workspace/config/workspace.yaml`, outside the extraction
   budget. **It is OFF** (`writer.api_enabled: false`, anooj 2026-11-17): until
   the team picks its model, proposals are written in Claude Code from exported
   material and come back through `ingest`, which runs the same checks.
   **Condition before `api_enabled` is set to true (Parvathi, #640 review,
   2026-11-20):** each call must ALSO be written to `spend_ledger`. The writer
   spends on the same OpenRouter key as the board, so its spend has to appear
   in one place with the board's. `cw_writer_run` and its own daily budget
   stay as they are.

   **Reel transcription in the Industry AI lane, PROPOSED 2026-11-26 (anooj;
   for Parvathi's review, not in force until the PR adding it merges; #679
   step 2):**
   whisper.cpp, a speech-to-text model whose decoder is a language model over
   audio, writes down what a "not readable" reel says. It decides nothing:
   code matches the AI and industry terms in the transcript exactly as it does
   in a caption, and for its first week (shadow mode,
   `transcribe.affects_labels: false`) no label depends on it at all. Its
   known failure is words on music or silence that nobody said; `no_speech` is
   recorded, and the shadow week's hand-check reads flagged posts against
   their audio before any label may depend on a transcript. It runs on the
   GitHub runner's CPU with a pinned model file, so it spends nothing and has
   no `spend_ledger` stage. Not built yet: the media hosts' robots.txt leaves
   only Reddit and Bluesky video (the fetch exception below). Argument:
   `docs/proposals/iai-reel-transcription.md`.

   **Picture text in the Industry AI lane, PROPOSED 2026-11-26 (anooj; for
   Parvathi's review, not in force until the PR adding it merges; #679 step
   3):** Tesseract OCR, whose character reader is a neural network (LSTM),
   turns the text inside a "not readable" post's picture into characters. It
   decides nothing: code matches the AI and industry terms in that text as it
   does in a caption, and for its first week (shadow mode,
   `ocr.affects_labels: false`) no label depends on it. Its known failure is
   stray letters read from photos and art, which a short AI term such as `ai`
   could match; words under `ocr.min_confidence` are dropped, and the shadow
   week's hand-check reads flagged posts against their pictures before any
   label may depend on picture text. It runs on the GitHub runner's CPU from a
   pinned package, so it spends nothing and has no `spend_ledger` stage.
   Argument: `docs/proposals/iai-picture-ocr.md`.

   **The News editor-in-chief, PROPOSED 2026-11-30 (anooj; for Parvathi's
   review with the feat/data-representation PR, not in force until it
   merges):** a model reads the day's grouped stories, their candidate
   community posts and the evidence feed's reports, and proposes an EDITION
   for the public News page: a paragraph per story, the story order, merges of
   two groups, headlines to split out of a group, posts to attach or detach,
   and pairs of opposite views. Code checks every item at ingest
   (`judge/news_edition.py`, `check`) and stores a failing one with its
   reasons, never corrected: a paragraph runs the feed's paraphrase checks
   (`judge/feed/checks.py`) against the story's own headlines and briefs;
   order, merges and splits must name stories and headlines in the pack, and a
   split never takes a story's lead headline; a post must be that story's
   candidate and showable under `contract/publication.yaml`; a pair of feed
   reports must carry opposite extractor polarities. A person approves the
   edition item by item in Admin -> News edition and may strike any item; only
   approved, unstruck, passing items reach `/ai-news`, and each paragraph is
   labelled as editor-written and person-approved.

   **IT IS THE FIRST CALLER WHERE A MODEL PROPOSES AN ORDER AND A GROUPING,**
   and this rule says no model takes part in ranking or counting, so the
   conditions are the point (Parvathi, #701 review, 2026-11-30): the order of
   Most discussed is the editor's only when a person approved that item, and
   the page then says "in our editor's order, approved by a person"; strike
   it, or approve no edition, and code's order by how many sources carried each
   story returns. A merge or a split changes what code COUNTS - the "N
   sources" figure and the coverage strip are recounted over the approved
   grouping, never written by the model - and the same strike returns code's
   grouping. No score, weight or count is ever proposed by the model.

   **Not checked:** faithfulness beyond numbers, copying and links, whether
   merged or split headlines really are one event or two, and whether a pair
   with a community post really disagrees (code cannot read that post's side,
   so the item tells the approver to check). **Today it is Claude Code, run by hand** (`scripts/
   news_edition.py export` / `ingest`), so it spends nothing on the board's
   key; an API caller would need `spend_ledger` rows (stage `edition`) before
   it runs. Daily. Argument: `docs/proposals/news-editor-agent.md`.

   **Our reports, PROPOSED 2026-11-30 (anooj; for Parvathi's review with the
   feat/data-representation PR, not in force until it merges):** a reporter
   writes 3-5 journalistic reports a day for the News page's first column,
   from everything the board holds - publishers' headlines and briefs, the
   evidence feed's paraphrases and this board's counts, AI Watch / Industry AI
   posts, approved AI updates and our published blogs (`judge/news_reports.py`
   `export_pack`). Code checks every part at ingest (`check`): each paragraph
   cites its sources and carries only numbers those sources carry (the feed's
   `number_problem`, a dated record's date included); no written part copies
   more than `max_copied_words` from a source's own words; no URL or handle,
   and a domain-like name only when a cited source spells it so; a quote is an
   exact substring of a publisher's brief or our own blog (rule 1) - an
   engineer's words appear only as their platform's embed or our paraphrase,
   and Reddit and X only as embeds by id; lengths and counts are within
   `contract/news_reports.yaml`. A report with any failing part is stored as
   refused, never corrected, and can never be approved. A person approves or
   rejects each report in Admin -> News analysis; only approved reports are
   public - shown to readers as **Analysis** (anooj, 2026-11-30) - and each
   says under it how it was made. **Not checked:** faithfulness beyond numbers
   and copying, and fairness - the approver's job. It decides nothing the
   board computes. **The writing is Claude Code, run by hand**
   (`scripts/news_reports.py export` / `ingest`), so the text spends nothing.

   **1 or 2 in every 5 pieces in each content section end on our product,
   marked as such** (anooj, 2026-12-14; Parvathi, #752 review). In the Blogs
   section (posts, topic posts and guides), the industry blogs and these
   reports, `contract/kite_pulse_mix.yaml` counts every five stored pieces and
   refuses one that breaks the count (`judge/kite_pulse_mix.py`). Such a piece
   is problem first: the product, Kite Pulse, is named only in its closing
   section, with figures from the product overview alone, and code checks that.
   Every page and every card showing one says so before it is read
   (`web/src/kitePulseNote.js`), and so does a glossary entry ending on it.
   Code cannot check that the problem really fits the product, so a writer with
   no real fit records a SKIP with its reason (`scripts/kite_pulse_skip.py`)
   rather than stretching one; the count takes the skip toward its minimum and
   never toward its maximum. A refactor that drops the count, the mark or the
   skip breaks this rule.

   **Its pictures are real photographs or GENERATED ILLUSTRATIONS, and since
   2026-12-03 a model may make them again** (see below). From 2026-11-30
   (anooj: "Do not call openrouter models for generating pictures"; chose a
   free photo library) they were photographs only. The reporter searches Unsplash's official API
   (`scripts/news_reports.py photos`), looks at the candidates and names one
   photo by id; `judge/news_report_photos.py` fetches it at ingest and shows it
   as Unsplash's terms ask - hotlinked from Unsplash, credited "Photo by
   <photographer> on Unsplash" with both linked and `utm_source` on each link,
   its use recorded once through the photo's download_location, sponsored
   results never offered, the board's identifying USER_AGENT on every request.
   It is an official API, so it needs no scraping exception, and it spends
   nothing. A photo that cannot be fetched refuses the report. Publisher
   pictures (the News page's link-preview exception) remain allowed but the
   reporter prefers photos, since some publisher images are illustrations.

   **Generated pictures are ON again, recorded 2026-12-03 (#715; anooj: "this
   time use a reasonable openrouter model for image generation, use cheap model
   like Flux 3 image"). Parvathi approved it verbally the same day, as anooj
   reported; she was not available to review the PR in writing, so it merged
   after a second, independent review pass - her written review is still
   welcome and any change it asks for is a follow-up.**
   `picture.enabled: true`, `picture.model: black-forest-labs/flux-3-image`,
   `picture.daily_budget_usd: 1` in `contract/news_reports.yaml`. The reporter
   writes a scene prompt; code refuses one naming a company, product or model
   (`picture.refuse_words` and every word of a model name in the pack) and
   appends `picture.style` (a documentary photograph; no text, logos or
   recognisable real people). The picture is kept in `news_report_picture`,
   served only once its report is approved, labelled `picture.label` ("AI-
   generated illustration") wherever it shows, and the approver sees it beside
   its report and its prompt before approving. Each call is a `spend_ledger`
   row of stage `report_picture` at OpenRouter's reported cost (unreported is
   unpriced, never free), outside the extraction budget, and no call is made
   once the day's recorded spend reaches the cap - or once any call that day
   went unpriced, since the cap can no longer be checked. **Measured 2026-12-03, 11
   calls to black-forest-labs/flux-3-image at `resolution: 1K`, 16:9
   (1360x768 PNG): $0.048 each as OpenRouter reported, $0.528 in all** - 10
   report pictures and 1 probe, so the $1 cap is about 20 pictures a day. An
   image-only model is served only by `/api/v1/images` (`picture.endpoint:
   images`); the first attempt at that batch went to chat/completions, which
   answered 404 for all 10 calls (none billed) and stored the 10 reports as
   refused. A photograph or the publisher's picture is still allowed per
   piece; `picture.enabled: false` stops every new generation.

   **The first model was dropped for its price.** From "Start phase 2, generate
   pictures" (2026-11-30) until the instruction above, the same path ran on
   bytedance-seed/seedream-5-0-pro. **Measured 2026-11-30, 3 calls: $0.09 each
   as OpenRouter reported, $0.27 in all**, against the $0.003 its listing
   showed. Those calls are `spend_ledger` rows of stage `report_picture`
   (migration 20261130T1600, applied to the shared database 2026-11-30).

   **AI in industries blogs, PROPOSED 2026-12-01 (Parvathi, #705; for Anooj's
   review, not in force until it merges):** stories for Blogs -> AI in
   industries, one industry each, are written by hand in Claude Code from the
   Industry AI posts in the database, so a model writes public prose, as with
   Our reports. Code checks each story at ingest (`judge/industry_blogs.py`
   `validate`) and refuses it, never corrects it: every field present, a known
   industry and format, the body exactly what an HTML allowlist keeps (nh3: no
   script, handler or non-http link), X and Reddit only as embed blocks carrying
   a fixed label, never a post's own words, the reference count equal to the
   story's own list, and a cover that is well-formed SVG. A person approves each
   story in Admin -> AI in industries blogs; only approved stories are public.
   **Not checked:** numbers against their sources, copying from a source, and
   faithfulness - the sources are stored only as links, so there is nothing to
   check them against. Those are the approver's until the sources' text is
   stored with each story, which must happen before the planned writer agent
   exists. It decides nothing the board computes and spends nothing on the
   board's key.

   **Jev on browser-feed posts, PROPOSED 2026-12-11 (anooj; for Parvathi's
   review with #743, not in force until it merges; it already runs as part of
   that local trial, see the fifth exception):**
   `collect/browser_feeds/jev.py` asks a decision model (`typesafe/jev-1.14`,
   OpenRouter's decisions endpoint) frozen questions about each organic post a
   browser-feed session read (the fifth exception below): would a reader want
   it (a probability), which relevance tier by meaning, what kind of post, and
   which of the team's 17 categories. **It is SHADOW, and decides nothing:** its
   answers are stored on the session record on one machine and set no status,
   no sample, no review-page line, no page and no table. The review page never
   shows them, so the person judging the sample is not anchored on them. Code
   checks every answer - a probability from 0 to 1, a choice one of the
   question's own keys - and stores a failing one as `invalid`, never
   corrected; a failed call is `failed`, never read as "not useful" (rule 6).
   The questions are frozen in `contract/browser_feeds.yaml` (`jev.questions`,
   `jev.category_questions`, their hash on each session, a test pins it), and
   what Jev is shown is versioned on each session (`jev/3`: the post's text,
   author, community, media counts, a quoted post's words, a card's tags).
   It reads every platform's posts, X's and Reddit's included: the team is not
   concerned by those platforms' terms and directed this to go ahead
   (2026-12-11), which answers the #725 condition for this lane.
   Its cost is OpenRouter's own figure per call, capped per session
   (`max_per_session`, `max_cost_usd_per_session`), on the board's OpenRouter
   key, and **every answered call is a `spend_ledger` row, stage
   `browser_feed`** (Parvathi, #743 review, the #640 condition), outside the
   daily cap. The collector may not import `judge/`, so
   `scripts/browser_feeds.py` writes the rows from the session records after
   each `run` and `jev` (`spend` does it by hand) and marks each answer so no
   call is recorded twice. They go to the local ledger file and then, as one
   batch, to the shared table where `DATABASE_URL` is set (migration
   20261211T1200, applied 2026-12-11); where it is not, or the database does
   not answer, the run says so and `scripts/backfill_telemetry.py --apply`
   sends them later. **Condition before its
   answers order, filter or reach anything off that machine:** it ships as a
   weight first (rule 8), promoted only on its measured agreement with a
   person's verdicts. Those measurements stay local until anooj publishes
   them. **Not checked:** whether an answer is right; the verdicts measure
   that.

   **The browser-feed selection, PROPOSED 2026-12-11 (anooj; for Parvathi's
   review, not in force until the PR adding it merges; it already runs in the
   fifth exception's local trial): a model's answer is each browser-feed
   post's status, SELECTED or SKIPPED.** `collect/browser_feeds/selection.py`
   runs the YouTube lane's selection (the team's multi-signal selection as
   that lane ported it, with its fixes and lane rules) over every organic post
   a session read, so the two lanes run one logic and can later be joined. It
   replaced this lane's code-only relevance tiers as the posts' label on
   2026-12-11; the tiers stay as a recorded field that decides nothing
   (`collect/browser_feeds/tiers.py`), read only by the fifth exception's
   condition 8 (Parvathi, #746 review, 2026-12-14). Round 1 is
   code (keywords: the lane's library plus registry model names, SELECTED at
   `selection.round1_select_at`); a trusted account is selected by code; every
   other post goes, 20 to a request, to Round 3, where the team's prompt
   (`collect/browser_feeds/prompts/multi_signal_selection_prompt.txt`, with our
   note on feeds and our industry note at its head) asks for seven 0-10
   scores, a status and a reason per post. **The model's status is the post's
   status**, as in the YouTube lane, unless it breaks the prompt's own written
   rule (condition 3). Code then applies that lane's rules on
   top of it, unchanged: PORT FIX #7 keeps a Round 1 skip unless the model's
   AI relevance, or (ours) its user interest, is 8 or more; a news account
   below `news_min_importance` is skipped; of near-duplicates (Jaccard 0.80 or
   more) one is kept.

   **THIS IS A MODEL TAKING PART IN FILTERING, WHICH THIS RULE FORBIDS, so the
   conditions are the point:**

   1. **SKIPPED removes nothing.** Every post stays on the session record with
      its status, scores and reason; the status is a label, as the tiers it
      replaced were. It chooses which posts the review page suggests a person
      bookmark or mark "Not interested" and which accounts it suggests
      following - a person does each act, or none (fifth exception, condition
      2). **It is not condition 8's measure:** the status steers the account
      through those suggestions, so if the same model's scores also measured
      whether steering worked, a rise could mean the feed matches what that
      model likes. Condition 8 counts the code-only tiers instead. Nothing the
      status decides reaches a reader, a page, a table or a payload (fifth
      exception, condition 6).
   2. **The person's measure does not lean on it.** The review page's sample
      is drawn at equal chance from every eligible post, SELECTED or SKIPPED,
      and hides each sampled post's status, so the person's verdicts measure
      the status rather than inherit it (rule 8).
   3. **Code checks every answer and corrects none.** A reply is read only
      for the prompt version it answers. A decision whose status is not
      SELECTED or SKIPPED, or whose seven scores are not integers from 0 to
      10, is stored as invalid with its reasons, and that post takes the
      team's code-only composite, recorded as decided by `fallback (invalid
      answer)`; a post the reply leaves out takes it too. **A status that
      breaks the prompt's own rule** (any signal 7 or more, or the composite
      5.0 or more, is SELECTED; otherwise SKIPPED) **is not kept: code's rule
      decides that post**, and the model's status is recorded beside it as a
      disagreement (`model_status`), since keeping it would put the model's
      word over a rule we wrote down (Parvathi, #746 review). Each session's
      report counts invalid answers and disagreements, so how often the model
      and the rule differ stays visible.
   4. **Today the model is Claude Code, answering by hand** through files
      (`selection/<session>/<prompt version>/NN.prompt.txt`, answered in
      `NN.reply.txt`), so it spends nothing on the board's key; while a reply
      waits, the code-only composite decides and the session says so. An API
      caller would need `spend_ledger` rows (stage `browser_feed`) before it
      runs. The exchange folder and every stored reason are deleted with the
      posts' text after `retention.clear_text_after_days`, since a reason can
      restate a post.

   **SELECTED is most posts, so what it adds is the SKIPPED share.** On the
   trial's home sessions it selected 102 of 138 organic posts on X (4
   sessions) and 56 of 96 on Reddit (3 sessions), 2026-12-09 to 12-11, all
   selected again on 2026-12-11 with Round 3 answered by hand. What it adds
   over "organic" is what it skips - 36 of 138 on X, 40 of 96 on Reddit - and
   its value depends on the sample's verdicts, not on its count.

   **Not checked:** whether a score or a status is right. The sample's
   verdicts measure that, and stay on that machine until anooj publishes
   them, as Jev's do.

   **The YouTube lane's model steps, PROPOSED 2026-12-14 (anooj; for
   Parvathi's review with the PR adding `youtube_lane/`, not in force until it
   merges):** `youtube_lane/` is the team's YouTube system, copied in. Its
   own files stay as the team wrote them, and every change is marked
   `PORT FIX` or `LANE RULE` and listed in `youtube_lane/port/MANIFEST.md`.
   It calls a model at eight steps:
   - keyword mining;
   - selection (SELECTED or SKIPPED per video, the team's multi-signal
     prompt);
   - the caption article;
   - the system-topic classifier;
   - the category classifier;
   - caption topics;
   - the feed topics' grouping and the feed topic article
     (`src/agents/topic_articles.py`, from the browser feeds' SELECTED
     posts; see the last paragraph).
   **Today every one of them is Claude Code, answering by hand**
   (`LLM_BY_HAND=true`, `youtube_lane/src/services/llm_by_hand.py`: a
   request is a file in `var/llm_by_hand/`, the answer is the matching
   `.reply.txt`). Any
   other model is refused. Each call is a row in the lane's own
   `llm_usage_log` as `claude-code-by-hand` with cost NULL, and nothing is
   spent on the board's key. **An API caller would need `spend_ledger` rows
   (a stage of its own) before it runs**, as the #640 condition asks of the
   content workspace's writer.

   **A paid model for those steps, PROPOSED 2026-12-17 (anooj; for Parvathi's
   review, not in force until the PR adding it merges and its migration has
   run):** by hand, nothing moved unless someone answered. On 2026-12-16 the
   lane stored 68 videos and selected none, and on 2026-12-17 the first
   scheduled Home run selected 0 of 17, because no reply was waiting; the
   lane held 2 keywords, and no article had been written since 2026-12-15.
   anooj's decision: `deepseek/deepseek-v4-flash` (OpenRouter's "DeepSeek V4
   Flash 0423"; chosen over V4.1 Flash the same day) for every step above,
   capped at $0.50 a day. Jev was considered for selection and not taken: it
   answers a fixed question with a number or an option, so it cannot write a
   keyword list, a reason or an article, and on 585 browser-feed posts answered
   by hand (2026-12-09 to 2026-12-17, five platforms, not YouTube videos) it
   said yes to 190 where the by-hand answer selected 370.
   - **The gate** (`youtube_lane/src/services/llm_gate.py`). With
     `LLM_BY_HAND` off, a chat request reaches OpenRouter only when it names
     `LANE_LLM_MODEL`, today's reported cost is under
     `LANE_LLM_DAILY_BUDGET_USD` and today's calls are under
     `LANE_LLM_MAX_CALLS_PER_DAY`. **None of the three has a default** (rule
     12): a missing or unreadable one refuses. A refusal answers 503, so the
     team's code takes the same fallback it takes when by-hand has no reply,
     and the refusal is written down. **A call counts when it is let
     through**: the check and its record are one step under a lock across
     threads and processes, so runs that overlap cannot pass a limit by the
     number of calls in flight. **A streamed request is refused**, since it
     carries no cost to record (no team step streams, checked 2026-12-17).
   - **The model's name is read by the team's steps, not by the gate**: the
     Home and Subscriptions selection, the multi-signal score and the caption
     article read `OPENROUTER_MODEL` from the lane database's `settings`
     table, then the environment; the transcriber client and the two
     classifiers after an article read the environment only, and several fall
     back to a model of their own. Any of those that differs from
     `LANE_LLM_MODEL` is refused on every call, so `port/run_job.py` lists
     each mismatch before a run. **Switching the lane on sets three values
     together, to the same model:** `LANE_LLM_MODEL` and `OPENROUTER_MODEL` in
     the lane's `.env`, and `OPENROUTER_MODEL` in the lane database's
     `settings` table (then `LLM_BY_HAND=false`).
   - **A CALL NOT ANSWERED BECAUSE OF OUR OWN LIMITS LEAVES ITS VIDEOS
     WAITING, NOT DECIDED** (`youtube_lane/src/services/llm_waiting.py`, since
     the #795 review). "Our own limits" is two causes, and only these two: the
     gate refused the call (its cap, its budget, a setting naming another
     model), or by hand had no reply or was asked for another model. Both are
     noted on the asking thread, and the step that asked then writes no
     status, score or reason for those videos and lists them by step in
     `var/llm_waiting/waiting.json` on the lane's machine:
     - **Home**: no split-and-retry, no coverage retry, no fallback fill and no
       force-fill for them; the next Home run takes them back through the
       same prompt from their last run item, even when Home does not show
       them again.
     - **Subscriptions, first round**: the next Subscriptions run sends them
       with that run's new videos (only new videos were ever sent, so nothing
       else would).
     - **Subscriptions, second round (the multi-signal score)**: no code score
       is written; the next scoped run scores them. Until then they keep the
       first round's model verdict, so a video the first round SELECTED can
       get captions and an article before its second score. A person still
       approves each article, and no page shows that score: the board's
       article pages, the Reader and the Admin copy carry no
       `importance_score` at all (`scripts/sync_lane_admin.py`,
       `judge/video_articles.py`, checked 2026-12-17), and the lane's own
       multi-signal views count a video with none as unscored, never as low.
     - **The keyword search**: the next keyword run sends them, found again
       or not.
     A listed video leaves the list only when something writes a decision for
     it or it is no longer NEW; it is never dropped for age (rule 6).
     **The list is visible and never read as empty.** Every `port/run_job.py`
     run ends with how many videos wait, by step, next to the spend line, and
     a step that lists videos logs how many wait for it then (rules 4 and 9:
     days of refusals must not read as a quiet lane). A list that cannot be
     read stops every reader rather than reading as empty; before any job,
     `port/run_job.py` moves it aside, prints the file it went to and stops
     that run with exit 1. The next run starts an empty list, and the videos
     on the moved file wait for a person to repair it and move it back.
     **Videos a fallback decided before this was built are not on the list
     and are not re-sent** (the 17 Dec Home run's 17 among them): they
     keep their code verdict, marked on Home as the team's fallback (anooj,
     2026-12-17: not re-queued).
     **There is no size limit, so the first run after a long silence sends
     everything waiting for its step**: this run's own videos first, then the
     waiting ones, oldest first (the multi-signal score takes them with its
     scoped videos, newest created first), in the step's usual chunks - 20 a
     call for Home (its `HOME_SELECTION_CHUNK_SIZE` setting) and both
     Subscriptions rounds, 15 for the keyword search, as the code read on
     2026-12-17. So N waiting videos add about N / 20 calls to that run. The
     day's call cap bounds it: a chunk the gate refuses goes back on the list
     (its `times` count raised, its first `since` kept) and the next run
     takes it, oldest first again.
     **Every other failure is the team's, and their fallback still handles
     it**: a model error (5xx, timeout), an unreadable answer, a missing API
     key. That fallback is a code verdict, and on Home it is marked with the
     team's fallback rationale and not recorded as the first selection (lane
     rule, 2026-12-14). So a video refused at the cap and a video the model
     failed on are now different records. The caption article already left a
     refused article for the next run, within the 14-day lookback.
   - **The call cap exists because a cost not yet reported is not $0** (rule
     6): the budget counts reported costs only, and the count bounds the rest.
     anooj set it at **400 calls a day** (2026-12-17). The values live in the
     lane's local `.env`, not here, so this is a record of the decision.
     **On this model the call cap binds first, not the budget**: an ESTIMATE,
     not a measured cost, of about $0.00083 a call, from the median size of
     the 15 by-hand selection requests answered on 2026-12-17 (characters / 4
     as tokens: about 4,800 in and 2,200 out) at OpenRouter's list price
     that day ($0.09 and $0.18 per million), puts 400 calls near $0.33. An
     article call carries a whole caption and costs more than this median.
   - **Every call is a `spend_ledger` row, stage `yt_lane`**, at the cost
     OpenRouter reported (`scripts/yt_lane_spend.py`, from the gate's own
     record; migration 20261217T0900). **It runs after every job run**,
     scheduled or by hand, on the lane's machine where the record is
     (`port/run_job.py`); it writes to the board's address, never to
     `DATABASE_URL`, which there is the lane's own database. The lane's
     `llm_usage_log` is not the source: its cost column can hold the team's
     token estimate. A call with no reported cost is not written until
     OpenRouter gives one, and a call let through whose answer was never
     recorded is reported as billing unknown. The stage is outside
     `EXTRACTION_DAILY_BUDGET_USD`.
   - **Whether OpenRouter puts the cost on these responses is not yet
     known.** If it does not, the budget never binds and the call cap is the
     only limit. The first day's record, with how many calls carried a cost,
     is posted before the lane runs on its own.
   - **What does not change:** the prompts are the team's; code checks every
     answer as above; SKIPPED removes nothing; the skip sample still runs; a
     person approves each article before a reader sees it; the selection gate
     is still unmeasured (rule 8), and a different model answering it makes
     the earlier by-hand choices a separate population, not a baseline.
   - **Not yet measured:** this model's cost per run and how its selections
     compare with the by-hand ones. The first runs after the merge are watched
     and their figures posted with the PR's follow-up.
   - The browser feeds' own selection (the next entry) still answers by hand:
     it reads reply files, not this transport. Moving it is its own change.

   **Selection is a model taking part in filtering, which this rule forbids,
   so these are its conditions.**
   - SKIPPED removes nothing: every video stays stored with its status and
     reason.
   - What selection decides is which videos get captions and an article.
     **That makes it a GATE, and its error rate is NOT MEASURED** (rule 8):
     nobody has yet counted how often a skip is wrong. Until that is
     measured, an equal-chance sample keeps a wrong skip visible. Every
     SKIPPED video, whatever skipped it, gets exactly one draw before the
     caption job picks its candidates, and `skipped_sample_rate` of each
     batch (0.2, rounded up; `youtube_lane/config/selection_audit.yaml`)
     goes on to captions and an article like a SELECTED video
     (`src/agents/skip_audit.py`, table `skip_audit_draw`, which keeps every
     drawn and undrawn row so the denominator stays with the sample). Admin
     marks those videos and articles "skip sample".
   - A person reads a run's choices in an export and marks their own
     verdict beside each one (`port/export_choices.py`); its `skip_audit`
     column names the sampled ones. The verdicts on the sample are the
     measurement. Until enough exist, the gate stays unmeasured, and this
     entry says so.
   - With no reply waiting (`LLM_BY_HAND_WAIT_SECONDS=0`), the team's
     code-only keyword pre-score decides.

   **What code checks, and what it does not:**
   - **Articles.** Every quote in an article must be found in the exact
     caption text the writer was given (`src/agents/article_quote_check.py`).
     One miss and the article is not stored, and nothing is corrected.
   - **Caption topics.** Each topic's segments, personas, categories and
     tags must exist, and every number in digits must appear in the
     captions (`src/agents/caption_topics.py`, `check_topic`).
   - **Not checked:** who a quote is attributed to, and whether the prose
     is faithful.
   - **A person approves each article** before the lane's readers' routes
     serve it (`va.status = 'completed'`, pinned by
     `tests/unit/test_user_articles_serving.py`).
   - **Where articles are shown, and where not.** Approved articles show in
     Admin -> YouTube lane -> Reader, which reads the lane and so exists only
     where `YT_LANE_URL` is set (the dev server).
     **PROPOSED 2026-12-14 (anooj; for Parvathi's review with the
     feat/yt-video-articles-public PR, not in force until it merges): approved
     CAPTION articles are also public, on Blogs -> Videos.** A person runs
     `scripts/sync_yt_video_articles.py` on the lane's machine, and it copies
     each article the lane approves into the board's own table
     `yt_video_article` (`judge/video_articles.py`). The page and its routes
     (`/video-articles`) read that table only, never the lane, so the
     sentence below about `YT_LANE_URL` still holds.
     **Which videos are published is one setting, `publish` in
     `contract/video_articles.yaml`.** From 2026-12-14 it was
     `rapidapi_only`:
     videos found through RapidAPI (channel history, keyword search), never
     one the signed-in YouTube session was shown on Home or in
     subscriptions, which would make public what a logged-in session was
     shown (condition 6 below). The lane's `feed_type` holds only a video's
     latest sighting, so `rapidapi_only` also refuses any video the Home
     collector's tables record. **LIVE since 2026-12-29 (anooj; approved by
     Parvathi the same day, #868): `rapidapi_first`**, which also publishes a
     video the session was
     shown LATER, when the lane's channel-history record of it is older than
     its first signed-in sighting. The lane knew of that video without the
     login, so publishing it makes nothing public that the login gave us. A
     video the session was shown first, or one with no dated RapidAPI record,
     stays private, and
     so does every video whose feed type is Home, New to you or
     subscriptions. The order is what decides, because a history record
     alone can be a signed-in video written down again (the collector's fallback;
     the contract file says how). `all_approved` publishes both kinds and is
     not in use. One article per
     video, the newest approved one. Code refuses a row with no title or
     body, a malformed video or channel id, or markup, and stores it nowhere.
     A row is never deleted, only withdrawn, with its reason, and its address
     then says so: the lane stopped approving it (`lane`), a newer article
     about its video replaced it (`superseded`), or its video is no longer
     one the sync publishes (`not_eligible`); the sync brings each of those
     three back when the lane offers the article again. An article the lane
     DELETED (its 60-day retention) stays public and the sync counts it
     (`gone_kept`), because a storage rule should not unpublish a page. **A
     person can take any article down on the board**: `--withdraw
     <article_id> --reason "<why>"` (a wrong article, a creator's request),
     recorded as `person` with that reason, and no later sync brings it
     back, even when the lane approves a changed version. The board's
     address comes from `VIDEO_ARTICLES_DATABASE_URL`, never the command line
     and never `DATABASE_URL`. Feed topic articles (`topic_articles`) are not
     copied: they come from browser-feed posts, which stay on one machine.
     Each page names and links the channel and the video on YouTube in its
     byline, and says the article was written by a language model from the
     captions, that code checked only its quotes, and that the person who
     approved it checked the rest, including who said what.
     **PROPOSED 2026-12-17 (anooj; for Parvathi's review with the
     feat/home-podcasts-first PR, not in force until it merges): the
     selection's FORMAT label orders the home page's video section.** This is
     a model's label taking part in ordering a public list, which this rule
     forbids, so these are its conditions:
     - The label is the selection's reading of the video (podcast,
       interview, educational, other; lane rule 4), copied as it is into
       `yt_video_article.video_format`. NULL when the selection gave none:
       unknown, never "other" (rule 6). Code refuses any other value.
     - It puts a video into one of TWO GROUPS by a rule in
       `contract/video_articles.yaml` (`home_first`: the formats it names,
       uploaded within `within_days`), each newest first. No score (rule 3),
       and an unlabelled video is in the second group.
     - The section says the rule in words, and every card the rule lifts
       shows its label, so a reader can check the order against the labels.
     - A person approved every article in the section before it was public.
       But the label is on the video, not the article, and it is **not
       checked by code**, so a talk labelled "podcast" is lifted. **The
       approval screens show the label beside the title** (Admin ->
       YouTube's article list and the To do page, with "no format label"
       when there is none), so the person who approves can check it.
     - **The labels come from two populations, measured separately.** Up to
       the paid model's switch (#795), the selection was answered by hand in
       Claude Code: every label the home page could lift at the time of this
       PR was given that way. That is 13 articles on 2026-12-21, all channel
       history, while the paid model's only calls so far were Home
       recommendations. After the switch, DeepSeek gives the labels. The
       #758 hand-check is of the first population only: on 2026-12-21 a
       person marked all 13 lifted labels right, and the 7 labelled
       "other" or "educational". All 13 were uploaded 5 to 16 days before,
       inside `within_days`. For each video the person opened it on
       YouTube and skipped through it, and read the lane's write-up; no
       video was watched in full. The second is
       checked the same way on a sample of its own labels once it has lifted
       some, and until then the first check says nothing about it.
       **A third population, 2026-12-22:** 123 approved videos had no label
       (70 of them never scored, being trusted channels' uploads), and
       Claude Code labelled them by hand from title, channel and the
       approved write-up's summary, at anooj's request; each carries
       `format_by` in the lane's `importance_breakdown`, so it can be told
       apart from the selection's. 17 podcast, 11 interview, 53
       educational, 42 other. **Held; not on the board until a person checks
       a sample** (Parvathi, #836 review): each was moved to `format_held`,
       which the sync does not read, so none reaches the board, and a sample
       of up to 10 per label is checked by a person other than the one who
       labelled them. If more than 1 in 10 are wrong, all 123 go back to
       unlabelled; otherwise they move back to `format`.
     - **A wrong label cannot be cleared on its own.** Today the only way to
       take a wrongly lifted card off the home page is to withdraw the whole
       article (`--withdraw`). Setting just the label to unknown would need a
       person's override that the next sync keeps, and none exists. It gets
       built if the hand-checks find wrong labels often enough that
       withdrawing articles costs good write-ups.
     - It orders the home section and, **PROPOSED 2026-12-23** (anooj: the
       Videos page is to match the home section; for Parvathi's review with
       the feat/videos-page-watched-and-discussed PR, not in force until it
       merges), the Blogs -> Videos page, renamed "Watched and discussed" at
       the same address, as its default order. The page says the rule in
       words under the list's title and labels each card the rule lifts,
       under the same conditions as the home section; the newest-first,
       newest-here and channel orders stay a choice away. Both places take
       the rule from one file (`web/src/ytlane/videoOrder.js`), so they
       cannot drift apart. Nowhere else.
     **PROPOSED 2026-12-22 (anooj: "podcasts and video with higher score will
     be showcased in the home page"; for Parvathi's review with the
     feat/home-high-score PR, not in force until it merges): a SECOND group,
     videos the lane SCORED HIGHLY, comes after podcasts and interviews and
     before the rest.** The lane's importance score is a weighted sum in code
     of signals of which some are a model's readings of the video, so this is
     a model taking part in grouping a public list again, under these
     conditions:
     - **The score never leaves the lane.** The sync compares it on the
       lane's machine with `home_first.scored_high.min_importance` in
       `contract/video_articles.yaml` and copies only the answer,
       `yt_video_article.scored_high`: true, false, or NULL when the lane has
       no score. No column, payload, page or label on the board carries the
       score or the threshold (rule 3). The sentence above that the board
       carries no `importance_score` stays true.
     - **NULL is unknown, never low** (rule 6). A trusted channel's upload is
       selected without a score, or with a FIXED 90 given for its channel
       (`auto_selected` in its breakdown), which reads nothing about the
       video, so the sync treats that 90 as no score. Either way it sits in
       the last group with the rest, and the section says "scored highly",
       never that the rest scored low. Measured 2026-12-22 on the lane's
       local database: 76 of 145 approved caption articles on publishable
       videos had a score; 7 approved videos carry the fixed 90, all from
       the signed-in Subscriptions feed, which is not published.
     - **The section says in words what the score rewards** (Parvathi, #836
       review): "mostly how closely they are about AI and how many people
       are watching them", its two largest weights (AI relevance and
       virality, 25% each of seven signals, in the contract file), and names
       no figure.
     - **Three groups by a stated rule, each newest first**: the formats
       `home_first` names, uploaded within `within_days`; then videos scored
       highly in the same window; then the rest. The section says this in
       words and each card the second group lifts says "Scored highly", so a
       reader can check which group a card is in, though not the score
       behind it. That is this permission's cost, as with rule 3's first
       exception, and why the threshold sits in the contract with its
       measured effect (14 of the 76 at 45, on 2026-12-22).
     - A person approved every article in the section before it was public;
       the score is on the video, not the article, and is **not checked by
       code or shown on the approval screens**. Withdrawing the article is
       the only way to take a card out of the second group, as for a wrong
       format label.
     - It orders the home section and, PROPOSED 2026-12-23 with the format
       label above, the Watched and discussed page (`/blogs/videos`) as its
       default order, said in words there too and with "Scored highly" on
       each card it lifts. Nowhere else.
   - **Where the data lives.** The lane's database is its own
     (`yt_lane_dev` on the local Postgres), not the board's. The published
     copies live in the board's database (`yt_video_article`).

   **This goes past the fifth exception's condition 6, and that has to be
   agreed, not assumed.** Condition 6 says nothing a browser feed reads
   reaches a database, a page or a payload. This lane does three things
   with it:
   - **It stores feed topic articles.** These are prose written from the
     feeds' SELECTED posts, quoting only Substack, daily.dev and GitHub
     posts; X and Reddit are paraphrased. Code checks every quote, every
     number in digits, that there is no link or handle, and that the sources
     come from two or more platforms. A failing article is stored nowhere.
     The articles go in the lane's local database (`topic_articles`), and
     their sources go in as id, link and author, never as text.
   - **It shows them** in Admin.
   - **It lists the posts each feed session kept** in Admin -> YouTube lane,
     with up to 700 characters of each post's text (`/lane-admin/feed-posts`,
     read from the session records).

   All of it stays on the one machine that runs the feeds: the lane API
   serves only there, and the board's web app shows it only where
   `YT_LANE_URL` is set. **The deployed board never sets `YT_LANE_URL`**, so
   the Admin and `/blogs/videos` code can never reach the lane from
   production. This is checked in code, not only stated:
   `tests/test_yt_lane_never_reaches_the_deployed_board.py` fails if the web
   image (`web/Dockerfile`) takes `YT_LANE_URL` as a build argument or
   environment variable, or if its nginx config routes `/yt-lane`.
   **The proposed change to condition 6:** the feeds'
   material may reach the lane's local database and its local admin, on
   that machine only. Nothing it produces is deployed or shown to a reader
   until a separate change says so.

   **That separate change, PROPOSED 2026-12-14 (anooj; for Parvathi's review
   with the feat/lane-admin-on-board PR, not in force until it merges): the
   lane's admin, copied to the board for the deployed Admin.** Admin ->
   YouTube lane is the shared space for YouTube and the browser feeds, and
   the deployed board could show none of it. `scripts/sync_lane_admin.py`, on
   the lane's machine, calls the lane's own admin reads
   (`youtube_lane/port/lane_admin.py`) and stores each answer in the board's
   `lane_admin_copy`, one row per section, replaced on every copy. It runs by
   hand, and at the end of `port/run_job.py` and of `scripts/browser_feeds.py`
   `run` and `select`; a failed copy never fails the run. Its conditions:
   - **Signed in only.** `/admin/lane/*` (`judge/lane_admin_copy.py`) reads
     that table, never the lane, and no path of it is public. No reader sees
     any of it, so condition 6's "nothing reaches a reader" still holds.
   - **Feed posts carry their text** (anooj, 2026-12-14), at most 700
     characters each, as the local admin shows them, with author, community,
     selection's answer and a person's verdict. A post whose session started
     more than `retention.clear_text_after_days` ago has no text in the copy.
     **Retention holds in the database, not only on the page** (Parvathi, #756
     review, 2026-12-15): a copy keeps its text until the next copy replaces
     it, and copies stop whenever the lane's machine stops, so the board blanks
     old text IN THE STORED ROW (`lane_admin_copy.clear_old_text`) whenever the
     feed posts are served and every night (`scripts/sync_lane_admin.py
     --clear-old-text`, in `.github/workflows/scheduled-fetches.yml`). No ruling
     on these platforms' terms limits where read text is kept (anooj,
     2026-12-15): the team's go-ahead covers the feeds, and the developer terms'
     storage clauses (delete what is deleted, or no longer needed) apply the
     same on either machine; the 30 days apply here as there.
   - **Videos and channels the signed-in YouTube session met are in it**
     (Home, subscriptions), as the local admin lists them. The public page
     still takes only `publish` above.
   - **The deployed page says when each section was read** on the lane's
     machine, so an old copy never reads as now (rule 4). A section that could
     not be read is not copied, and the board keeps its last copy.
   - The board's address is `VIDEO_ARTICLES_DATABASE_URL`, as for the
     articles, and `--write` takes `judge/writeguard.check` like every other
     database script: ENVIRONMENT=development pointed at a shared database is
     refused, and a copy after a run reports that and the run carries on.

   **Approving the lane's articles in the deployed Admin, PROPOSED 2026-12-15
   (anooj; for Parvathi's review with the feat/lane-article-approvals PR, not
   in force until it merges).** The copy above was read-only, so an article
   could be approved only on the lane's machine. Now a person reads an article
   in Admin -> YouTube lane -> Articles and approves or rejects it with their
   name; the click is a row in the board's `lane_article_decision`. **The board
   still never calls the lane.** The lane's next copy collects the open
   decisions and applies each through the same command a person runs there,
   `youtube_lane/port/article_review.py approve|reject`, then closes the row
   with the article's new status or with the error that stopped it. Its
   conditions:
   - **A stored click is not an approved article** (rule 4). Until the lane
     applies it, the article keeps its status and the page says the decision is
     waiting for the lane; a decision the lane could not apply shows its error,
     and a person decides again. A waiting decision can be taken back.
   - **A decision is closed only on the lane's own record** of the change (the
     status `article_review.py` reports after its PATCH). Any other answer
     closes it as an error, never as applied.
   - Approval keeps the lane rule it always had: a person reads the article
     first (the page shows its summary, takeaways and body from the copy), and
     only approved articles reach readers.

   **Jev on AI Watch posts, in force 2026-12-13 as a shadow reader (#747, #760);
   DECIDES what AI Watch's list shows since 2026-12-21 (Parvathi; PROPOSED for
   Anooj's review with the feat/jev-decides PR, not in force until it merges;
   Anooj agreed to the four conditions below on #760, 2026-12-15):**
   `judge/industry_ai/kind_read.py` asks a decision model (`typesafe/jev-1.14`,
   OpenRouter's decisions endpoint) one frozen question about each kept AI Watch
   post a run stores for the first time (never an older post found again): what
   kind of post it is (`contract/industry_ai.yaml`
   `kind_read.kinds`), with a confidence. The answer is stored apart in
   `iai_kind_read`. **What it decides** (`kind_read.affects_labels: true`): **AI
   Watch's list leaves out a kept post Jev read as `selling` at 0.9 confidence or
   more** (`kind_read.hide`). Nothing else: no label, flag, show-bar point or total
   changes, the post stays stored and counted in every figure, no post is dropped,
   and the public readers (Community trends, the News page's community posts, the
   Analysis and industry-blog writers' material) do not read it - reading it there
   is its own change. **The four conditions, each met:**
   1. **Rule 2's scope is reworded** (the paragraph under rule 2, 2026-12-21), and
      this is one of the places a model decides by design.
   2. **A person read every post the rule would hide, in full, for the runs of 16
      and 18 Dec 2026, against the written meaning of `selling`:** 35 of 35, all
      selling (15 on 16 Dec across its 2 runs, 20 on 18 Dec; 22 Instagram, 8 X,
      5 Reddit). **WHO READ THEM: Claude Code read all 35 first, in full; Parvathi
      then read all 35 herself (the 5 it was unsure of, then the other 30) and
      found every one selling** - a pitch to comment for a guide, a course, a
      paid community, a book, a giveaway or an offer. (Anooj, #820 review, asked
      that the record say who read what.) The rule names 40 posts today: these 35, and 5 from the
      14 Dec run (3 Instagram, 2 Reddit) that #760 recorded as checked, not read
      again here. A first read from each post's opening lines had counted 30 of 35: the 5 it missed
      were useful posts that end in a pitch (a paid community, "comment X and I'll
      send you..."), which the meaning counts as selling, so the full text is the
      figure. **It measures what the rule hides, not what it misses** - the hide
      rule found 14 of the 24 hand-typed promotions on the 2026-12-04 pool - and
      the posts it hides are the model's own output, so this is no measurement on a
      population it did not choose (rule 8). Its stated cost: "selling" here
      includes a useful explainer that ends in a pitch, and a wrong hide stays
      visible through condition 3.
   3. **A hidden post stays countable:** AI Watch's list says how many it hid
      and offers the "Jev says: Hidden by Jev" filter; Admin -> AI Watch lists each
      hidden post with the confidence it was hidden at
      (`judge/industry_ai/view.py` `jev_hidden_posts`).
   4. **The 0.9 threshold is in the contract** (`kind_read.hide.min_confidence`)
      **with no default in code**, and the contract check
      (`kind_read.load`) refuses a block without a complete hide rule, whether
      `affects_labels` is on or off. `kind_read.enabled: false` stops the calls
      and the hiding together.

   Code
   checks every answer - one of the listed kinds, from the model asked for -
   and stores a failing one as `invalid`, never corrected; a failed call
   is `failed`, never read as an answer (rule 6). What it is shown is the post's own
   words and the text that came with its media, never picture text. Every call is a
   `spend_ledger` row, stage `iai_kind`, at OpenRouter's reported cost, outside the
   daily cap, under `kind_read.daily_budget_usd` read from every machine's rows; no
   call is made once a call that day went unpriced or the shared table cannot be
   read. **The calls made before migration 20261211T1300 adds the stage** (the
   2026-12-09 pool's 200 and the local runs') are rows in each machine's ledger
   file only, since the shared table refused the stage; they are sent there with
   `scripts/backfill_telemetry.py --apply` once the migration has run.
   **Measured 2026-12-09** on 195 hand-labelled posts drawn from staging
   (`docs/measurements/iai-kind-read-2026-12-09.md`): its kind matched the hand
   label on 134, and at 0.9 confidence or more on 68 of 78. **Condition before its
   answers hide anything (met 2026-12-21, condition 2 above):** that it ships as a
   weight first (rule 8), promoted only on measured agreement. **Not checked:** whether
   an answer is right, and what it misses; the hand check and the Admin list measure
   the first, and nothing yet the second.

   **Account discovery's account model, PROPOSED 2026-12-11, rewritten 2026-12-16
   and 2026-12-25 (Parvathi; for Anooj's review with #854, asked for in his second
   review; not in force until it merges). This is its one entry; rule 8's departure
   points here.** DeepSeek V4 Flash on OpenRouter
   (`judge/industry_ai/discovery_judge.py`, `contract/account_discovery.yaml`
   `judge`), one call for each account that passed every code step. It is the only
   model in this pipeline: Jev is not used here.
   - **What it proposes, and it copies no text.** It reads posts that code chose
     and numbered, read from the platform in the same run and stored nowhere, in a
     block the instructions say never to obey. It answers with the NUMBERS of its
     substantive AI posts (own use, experiment, tutorial, podcast, analysis or
     research), each with a kind and an industry or `general_ai`, plus a main
     industry, a category, whether the posts read as generated, and a reason. It
     gives no rating (since 2026-12-17), so a rating cannot disagree with its own
     list. (The first build asked for copied quotes and lost 14 of 97 answers,
     2026-12-11, to a quote that differed from its post after its 80th character.)
   - **What code checks** (`check`), storing a failing answer as `invalid`, never
     corrected: a forced tool call; the model that answered is the one asked for;
     every listed number is one of the AI posts sent, none twice; each industry is
     on the board's list or `general_ai`; each kind and the category are the
     contract's; a reason is given. A failed call is `failed`, never read as a low
     rating (rule 6).
   - **What code decides from it** (`rate`): the rating is the highest of
     `judge.standards` the listed posts in the main industry meet, then capped,
     each cap named: a `general_ai` account at `general_max_rating`; a
     `capped_categories` category (news curation, own product), posts that read
     as generated, or most posts linking to its own sites AND code seeing it
     selling, at `capped_max_rating`. Nothing listed is `nothing_listed_rating`,
     standards unmet is `unmet_rating`; the contract check refuses either at or
     above `keep_min_rating`. Every value is in the contract, with no default in
     code. The industry the keyword search guessed, the one code counted and the
     one the model named are shown side by side, each disagreement labelled.
   - **What the model's list therefore decides.** At `keep_min_rating` or more an
     account goes on To review, where a person verifies or rejects every one, and
     may file it under another industry. Under it, the account is set aside at
     step `model` (rule 8's departure, step 3), looked at again once after
     `lookup.low_rating_recheck_days`, and a second low rating is final.
     **A set-aside account rated `rated_list_min` or more is not hidden from the
     person:** it stays on the Rated list, the final ones included, and a person
     may verify or reject it there as on To review; one set aside later by
     another check is shown there but not decided there. A verify or reject of an
     account drawn for the audit and not yet read also records that reading, so
     the audit is not left short. **An account rated under `rated_list_min`**
     (nothing listed, filed as other) is on no list: it is counted under Set aside
     by step and reason, and drawn for the audit list like any other set-aside.
     Nothing is connected to AI Watch: a verified account is a list entry.
   - **Its rating is an unshown score under rule 3's first exception.** It is in
     no row the page reads and no payload: the set-aside reason is
     `under_keep_rating`, never the rating. It orders the To review and Rated
     lists, each as a whole (the page opens on all industries; an industry filter
     narrows it), then, between accounts rated alike, by the posts listed in the
     main industry and in all - the counts each row shows. The page says this in
     words. **The Info page explains the rule that decides who reaches To review**
     (the rating scale, the standards and caps from the contract) and shows no
     account's rating; that is a description of the rule, as rule 3's condition 2
     asks for in words, and Anooj agreed to it on #854.
   - **What is stored:** the rating, category, main industry, the generated flag,
     reason, the listed numbers with their kinds, and the openings
     (`judge.evidence_chars`) and links of at most `judge.evidence_posts` listed
     posts, cut by code. No other post text. The openings and the stored profile
     bio are cleared after the Industry AI lane's `retention.clear_text_after_days`,
     at the start of every run that is not a dry run, for both sources; until a
     schedule exists the page says "by the first run after" that many days.
   - **Spend:** every HTTP 200, and every failed call that reports usage, is a
     `spend_ledger` row, stage `iai_discovery`, at OpenRouter's reported cost,
     outside the extraction budget, under `judge.daily_budget_usd`; a call with no
     answer (a timeout) is written unpriced. Each row goes to the machine's file
     and, when it is made, to the shared table where `RAILWAY_DATABASE_URL` is
     set; the run sends what a slow connection left behind once more at its end.
     **The cap reads every machine's rows only where that address is set;**
     without it, it reads this machine's database and file, and the run log says
     which it read. No call is made once a call that day went unpriced or the
     spend rows cannot be read.
   - **Not checked:** whether a listed post really is first-hand, and whether the
     rating is right. The person, the audit list and the hand check measure that.

   The governing rule for anything added later:
   **an LLM may propose, it may never decide - except in the places this rule lists as
   deciding by design (the scope paragraph above), each under its own conditions.**

   **Code-only extraction was proposed and refused, 2026-08-18.** Dropping the
   model at E5 and keeping it only in the Ask box would remove an injection
   surface, a dependency and a source of nondeterminism, and it is not a cost
   question - the whole corpus extracts for **$1.84**, which is 887 threads at
   the measured $0.00208 each. Was `$2.12`, quoted with no denominator and
   computed from a token estimate that no run had produced; the tokens were
   measured 2026-08-19 (n=3 calls, one thread) and the figure fell.
   `docs/measurements/extraction-token-counts.md`. The conclusion is unchanged
   and was never cost-dependent - that is why this sentence says "not a cost
   question" and then gives one number rather than an argument.

   It was refused for one structural reason. **Rule 1 works because the
   proposer and the checker are different things.** The model proposes a
   quote; code checks that quote exists byte for byte in the text the model
   was shown. If code extracts, code picks the quote and code verifies its own
   pick - the check passes by construction. We would still have three-step
   verification, a green suite, and a `quote_verified` column that means
   nothing: a guarantee that looks like one and is not.

   The supporting evidence is our own. A pure-code matcher hit `free` inside
   *"freeze"* and `fusion` inside *"confusion"* on the easiest subtask in the
   pipeline - exact matching against a known list - and was invisible on an AI
   corpus until it ran on movie posts (`docs/measurements/control-and-reshape.md`).
   If code needs a boundary map and a control experiment to decide whether a
   four-character string is a model name, *"is this person complaining or
   joking, about which capability, under what condition"* is not the smaller
   problem.

   **The alternative was weighed, not dismissed.** A code-only board is
   possible as *high precision, low recall*: publish only unambiguously-phrased
   claims, discard the rest unread, and **say so on every page**. That is a
   real product and a defensible one. What it costs is most of the evidence,
   and the saying-so is not optional - silence about ambiguously-phrased
   failures reads as absence of failures, which is rule 4 at the largest scale
   it covers. Recorded here rather than left in a message, because a reason
   that lives in a conversation gets re-litigated by whoever finds the model
   call expensive in month four.

3. **No synthesised number reaches a page.** Every figure displayed is either
   *counted* (people, quotes, days) or *measured* (price, tokens). Consensus is
   a phrase assembled from counts, never a score. There is no 0-100 capability
   figure anywhere in the schema or the UI, **except the one category score
   permitted by the second exception below**, and only under its conditions.

   **An unshown score may ORDER a list, when every figure the list displays is
   a count.** This is the first of the two places a computed comparison is
   allowed, and the conditions are what keep it from being the thing this rule
   forbids:

   1. **The score is in no payload field.** A score in the API is one render
      away from a page, so it is computed where the list is sorted and
      discarded there. A score that reaches a field, a tooltip, a sort label
      or a number on screen is the breach, however it is computed.
   2. **The page says in words what the order rewards**, and names no formula.
      The reader can check the words against the counts on every row.

      The reader cannot reconstruct the order from the page. The words say
      what the order **rewards**, not by how much, so a row's position is not
      checkable against the counts beside it. That is the cost of this
      permission, and it is why it is one permission and not a general
      licence. (@parvathibntglobal, #472 review, 2026-09-25.)
   3. **Its weight lives in `contract/`** (rule 5) and has no default in code
      (rule 12).
   4. **It orders within a group that a stated rule defines, never across the
      groups.** A score must not decide that "nobody reported this" ranks with
      "people reported it failing" (rule 6) - the groups do that, in words.

   The instance, from 2026-09-25: the first group of a best-for or capability
   page ("at least one report of it working") is ordered by a Wilson lower
   bound on positive reports over reports that took a side
   (`judge/store/board_entries.py`, `_working_key`; z in
   `contract/board_ordering.yaml`). Neutral-only and problems-only models keep
   their own groups, ordered by report count. It supersedes the `listIntro`
   ruling that refused any merit ordering; ordering by positive COUNT stays
   refused, because it rewards volume and ignores the negatives beside it.

   Written into the rule rather than left in a PR because the next reader of
   `board_entries.py` will find a score there and, reading only the first
   paragraph, report it as a violation - correctly.

   **A second unshown score, PROPOSED 2026-12-04 (anooj; for Parvathi's review,
   not in force until the PR adding it merges): the Industry AI show bar.** It
   does not ORDER a list. It decides which kept posts a page SHOWS, so it is not
   the first exception, and that exception's conditions are kept with one
   change:

   1. **The score is in no payload field and no column.**
      `collect/industry_ai/score.py` adds a post's points, compares the sum with
      `score.bar` and discards it. Only the flag `below_score_bar` is stored.
   2. **The page says in words what the bar rewards** (news, research, tools,
      how-tos, uses, longer posts, figures) and what counts against a post
      (short posts, questions, heavy emoji), and names no points.
   3. **Its points and bar live in `contract/industry_ai.yaml`** and have no
      default in code.
   4. **(The change.) A post under the bar is counted everywhere and listed
      nowhere** (anooj, 2026-12-07). It stays stored; every count still
      includes it, and the AI in industries pages say how many kept posts they
      do not list, so the bar hides a post, never makes an absence (rule 4).
   5. **No public page is gated by it until its points are checked out of
      sample** (anooj, 2026-12-07, after Parvathi's #719 review). Community
      trends, the News page's community posts and the Analysis writer's
      material do not read the flag until a fresh pool, labelled before anyone
      looks at scores, has checked the shipped points. The change that records
      that check is what adds them.

   It is a weight in rule 8's sense: it hides, it never drops. **The shipped
   points are measured IN SAMPLE only:** fitted on 446 kept posts that anooj
   labelled, they pass 80 of one stratified pool's 149, 50 of them wanted, and
   that pool was among the 446. What was checked out of sample is a different
   pair, points fitted on the other two pools at bar +1: 79 shown, 46 wanted,
   about the same share as the type rule with more wanted posts shown. That is
   evidence for the method, not for these points
   (`docs/measurements/iai-score-bar-2026-12-04.md`). Condition 4 of the first
   exception (order only within a stated group) does not carry over: the bar
   reads type as one of its signals and decides what is shown, which is why
   this is proposed for Parvathi's ruling rather than taken.

   **A third unshown score, PROPOSED 2026-12-22 (anooj; approved in Parvathi's
   #836 review, in force when that PR merges): the YouTube lane's importance
   score, which puts a video in the home page's "scored highly" group** (and,
   PROPOSED 2026-12-23, the same group on the Watched and discussed page,
   `/blogs/videos`, by the same rule and code). It
   does not order within a group; it decides which of two groups a video is
   in, like the show bar. Its conditions are under rule 2 (the YouTube lane's
   entry, "a SECOND group, videos the lane SCORED HIGHLY"): the score never
   leaves the lane, only a yes/no/unknown answer is stored, the section says
   in words what the score rewards, and its threshold is in
   `contract/video_articles.yaml`, which also states the weights. **Unlike the
   first exception's condition 3, the weights are not set from `contract/`**:
   they are the lane's own code (`youtube_lane/src/scoring/importance.py`),
   written by the team's project, and the contract only records them. Listed
   here so the next reader of
   `scored_high` does not report it as a violation.

   **The second exception: ONE visible score, the category score on Compare.**
   Asked for by anooj on 2026-10-19: a comparison that listed every job,
   capability and metric with its counts was too long to compare on, and a
   reader wanted one figure per area. This permits that figure and nothing
   else. The first exception's condition 1 does not apply to it - this score
   is in a payload and on screen by design - so its conditions are stricter
   elsewhere, because a number on screen is read where an order is only felt:

   1. **One formula, in `contract/category_scores.yaml`**: 100 × the Wilson
      lower bound of positive reports over reports that took a side, counted
      in reports exactly as `_split` counts them, at the same `wilson_z` that
      orders the board. No second formula, no per-page tuning, no default in
      code (rule 12).
   2. **The counts it was computed from sit beside it, always** - positive,
      negative and neutral - so a reader can check the figure against its
      evidence on every row. A score shown without its counts is the breach.
   3. **Below `min_sided_reports` there is no score, not a low one** (rule 6),
      and "too few reports to score" renders distinctly from "no reports"
      (rule 4).
   4. **The page says in words what it is**: a summary of what engineers
      reported on this board, read by the extractor, not a benchmark and not a
      measurement of the model. And that it compares **models within a
      category**: a model's scores across categories are not comparable,
      because the categories differ in how their reports were filed (the
      contract file measures this).
   5. **Only the eight categories in the contract, only on Compare.** Not per
      slug or per job, not on the board pages, not in the model picker, not as
      a sort key elsewhere. A second visible score anywhere is a new amendment
      to this rule, not an extension of this one.
   6. **Metric polarity is not scored.** A metric row is shown as a report and
      moves no score; the contract file says why and measures the difference.

   Rule 2 still holds inside it: the extractor proposes each polarity label,
   and code counts. No model sees, computes or adjusts the score.

   The instance, from 2026-10-19: `judge/category_scores.py` computes it,
   `/compare` returns it per model as `reported.categories` with the rule
   under `category_method`, and `web/src/routes/Compare.jsx` (`CategoryScores`)
   renders each score with its counts. `tests/test_category_scores.py` pins
   the arithmetic and the conditions above that live in the markup.

4. **Silence is not criticism.** "Nobody has discussed this" must render
   distinctly from "engineers report problems". Absence of evidence must never
   read as evidence of capability.

5. **Config in versioned YAML, not code.** Thresholds, weights, half-lives, the
   capability list, alias variants and filter rules all live in `contract/`.

   **One deliberate exception (Parvathi, #640 review, 2026-11-20):**
   `judge/content_workspace/config/workspace.yaml` stays outside `contract/`.
   It holds settings that only the signed-in content workspace reads (platform
   rules, looks, topic recipes, the writer's switch and budget), and nothing on
   the board reads them. It is still versioned YAML. A setting the board would
   read does not belong there.

6. **A missing value is never silently converted into a definite one.** Absent
   data stays absent through every layer that reads it. An unpublished
   capability flag is not `false`. A NULL price is not free, and not the
   cheapest tier. An unseeded `reported_low` is not a threshold. Where a value
   is missing at the point it would have been used, **say so** - a caveat the
   reader can act on, never a silent exclusion.

   Rule 4 is this rule's display side. This is the data side, and **both lanes
   have broken it once**: `judge/`'s hard filter read an absent
   `supports_tools` as "cannot", taking a candidate list from 11 models to 1;
   GitHub Search silently discards the qualifiers in a query, turning a
   capability-scoped search into a bare alias match. Both surfaced as an
   absence with nothing on the page to disagree with, which is what makes this
   class of defect expensive - it looks like a considered answer.
   Both incidents are written up in `docs/contract-signoff-phase1-response.md`,
   which is where the rule was first stated.

7. **A figure travels with its denominator and where that came from.** Any
   number that reaches an argument, a page or a document states what population
   it was drawn from and how that population was gathered. `52.7%` is not a
   claim. `52.7% of 636 candidates retrieved for one model using that model's
   own variants` is a claim, and it is visibly not a naming rate.

   Rule 6's sibling. Rule 6 is a missing value silently becoming a definite
   one; this is a **real value silently answering a question it was not asked**.
   Three figures did that in one fortnight - `"context window"` present in 96%
   of returns and `"went back to"` in 100%, both measuring collocation
   frequency rather than a phrase operator, and 52.7% subject match, measuring
   the retrieval that produced the corpus. Each was load-bearing in an argument
   before anyone checked what it counted.

   This class survives inspection, which is what makes it expensive: a number
   looks like evidence, and a spot-check confirms it. **The check that catches
   it needs no suspicion** - ask what the denominator is and where it came
   from. If the answer is not beside the figure, the figure is not yet
   evidence. Applies to counts as much as to percentages: what the three shared
   was an unstated population, not a form.

   **It applies to claims about RISK, not only to figures**, and that form has
   no number in it at all - which is why the wording above misses it. *"Any
   branch older than the fix carries this defect"* is a true statement about
   what COULD be wrong, and with no population attached it reads as a statement
   about what IS. The population was 1 of 69 branches, and it was the one
   already being deleted. Same failure, same fix: name the denominator, and the
   worry changes even though the conclusion does not.

   Agreed by both engineers 2026-08-19, after E1 generalised from one instance
   without counting and E2 counted. Recorded because the risk form is the one
   that survives the rule as originally written - a reader checking "does this
   figure carry its denominator" finds no figure and moves on.

   Method and worked examples in `docs/measurements/README.md`.

8. **An unmeasured check ships as a weight, not a gate.** A check whose error
   rate has not been measured against a population it did not choose ships as a
   weight, a flag, or a recorded field - never a gate - and is promoted only
   once measured. A wrong gate's false positives are invisible: it drops the
   document, and an absence we *caused* reads as one we *found* - rule 4 one
   stage earlier, on what the pipeline discards rather than what the page
   renders. A wrong weight keeps the document and mis-ranks it visibly, which is
   the evidence that decides whether it should ever become a gate; so the
   direction is one-way, weight first and gate later on evidence, never the
   reverse.

   No test can tell a measured check from an unmeasured one - the measurement
   lives in a document - so this one is a **reviewer question** rather than a
   code constraint, the same shape as rule 7's: **what population was this
   filter's error rate measured on, and did the filter, or anything upstream of
   it, choose that population?** (The upstream clause catches the trap: "no, I
   used the whole corpus" is not an answer when the corpus is an earlier
   filter's output.) The PR template carries it. Settled twice - speaking on
   ModelRef, and the 8★ behaviour check - which is what makes it a rule rather
   than a precedent.
   Argument and both instances in `docs/weight-before-drop.md`.

   **A recorded departure, PROPOSED 2026-12-11, rewritten 2026-12-16 with the
   pipeline's rebuild (Parvathi; for Anooj's review with the account discovery
   PR):** account discovery SETS ASIDE accounts on unmeasured checks, and three
   of its steps do it (`contract/account_discovery.yaml`,
   `collect/industry_ai/discovery.py`):

   1. **Junk** (`junk`): selling, hiring, the bot list, not English, links
      only, generated filler, copying itself, automation-like volume, a
      posting flood, a brand account, one product with nothing first-hand. A
      share check needs at least `junk.min_flagged_posts` posts of its kind, so
      one post drops nobody. Read first from the search results, before any metered
      lookup, then again over the account's own posts. **Dropped for good and
      never looked at again** (Parvathi, 2026-12-16: "junk accounts can be
      dropped. no need to recheck if an account is found as bot's").
   2. **Enough to read** (`enough`): too few posts of its own, too few valid AI
      posts, or (since 2026-12-17, disc-6) fewer than `enough.min_industry_posts`
      AI posts naming ONE industry (by AI Watch's filing rule: two of its terms,
      one near an AI term; a post about the AI business - a stock ticker, or two
      words of stocks, chips, data centres, funding - names none, and an account
      mostly of such posts is labelled `ai_business`), or `role_industry_posts` with a bio job role
      in that industry (posts spread over several industries do not add up);
      and, since 2026-12-17 (Parvathi), any one of: under
      `enough.audience.followers_under` followers, under `posts_under` posts in
      all, or a median engagement of its own posts at most `engagement_at_most`
      (per platform: Bluesky 1, X 10; an account that passes the industry count
      gets `industry_engagement_at_most` instead, X 1). Not dropped and not
      rechecked on a schedule: a search that finds the account again after
      `lookup.recheck_days` looks at it fresh. Bluesky's values were chosen on the
      first Bluesky run's 199 accounts, so they are measured in sample only; X's
      are unmeasured.
   3. **Code's rating from the account model's list** under `judge.keep_min_rating` (rule 2's
      entry for the account model): looked at again once after
      `lookup.low_rating_recheck_days`; a second low rating is final, and one rated
      `judge.rated_list_min` or more stays on the Rated list, where a person may
      still verify it.

   Since 2026-12-17 (disc-6, Parvathi) the search step also holds back an
   author whose found posts all fall short of `search.post_engagement`: a post
   at least `min_age_hours` old with under `at_least` engagement on that one
   post (X 10, Bluesky 2; chosen on watched accounts' posts, so in sample only).
   The author is set aside at step `search`, reason `low_post_engagement`, not
   final (one already queued for a lookup keeps its place, 2026-12-30); a younger
   post is read again on a later run. The post counts are not
   stored. The searches ask for the top posts older than `min_age_hours`, and
   only accounts a search of the current version queued are looked up. Since
   2026-12-17 (Parvathi) the industry AI lane's kept keyword posts can stand in
   for the searches (`--archive`, Bluesky only, read-only, engagement read again);
   their accounts go to their own schema, `disc_archive`, never beside the search
   runs', and the page switches between the two. A search run skips every account
   those runs hold, in every state (Parvathi). Step 6's follower and posts-in-all
   floors are also read BEFORE the lookup where the search or the free bio read
   already gives them (same floors, so they set aside nobody step 6 would pass),
   and a found post that is a reply names no industry for the queue order.
   **The AI experts list (Parvathi, 2026-12-18):** an account step 6 would set
   aside for `few_industry_posts` alone that meets `enough.ai_experts` (followers,
   median engagement, AI posts and their share, little selling; an unknown count
   meets nothing) goes to To review on that list BY CODE, with no model call and no
   rating, and a person verifies or rejects it as on the industry lists. Its values
   were chosen on one kept-posts run per platform (in sample only); reach does not
   keep out engagement-bait, and the page says the list was picked by code.

   Its aim, in her words: "discover and store genuine accounts with real
   posts", and "llm judge is a paid stage so we should only let genuine and
   valid posts to reach there". What keeps a wrong set-aside visible:

   - Every set-aside is a row in `iai_set_aside` with its step, its reasons and
     the counts they were read from, counted by step and reason in the run log
     and Admin -> Account discovery.
   - **The audit list.** Each run draws up to `audit.per_step` of its
     set-asides at each of junk, enough and model, at equal chance within the
     step, except that `few_industry_posts` (the newest check) is drawn first,
     plus a group from the `low_post_engagement` hold-backs.
     A person reads them on the signed-in Discovered accounts page and marks
     each "rightly set aside" or "a genuine account"; that reading is recorded
     (`iai_decision`) and counted with its denominator, and moves no account.
   - **The lookup queue is an order, never a filter**, and
     `lookup.random_share` of each run's lookups is drawn at random from the
     whole queue, so the order can be checked against the draws.
   - `scripts/discovery_handcheck.py` measures every step against accounts a
     person labelled without seeing the pipeline's answer; the labels stay
     outside the repository.

   **No error rate is measured yet.** There is one unshown score and no shown one:
   the trust score proposed on 2026-12-11 is withdrawn, and code's rating of what
   the model listed orders the lists under rule 3's first exception (rule 2's
   entry) and is never sent. The page shows only counts, from the posts the model
   listed, beside the model's reason and evidence.

   **Account discovery's account model** has one entry, under rule 2: what it
   reads, what code checks, what it decides and stores, and its spend. Its
   set-asides are step 3 of the departure above.

   **Reddit community discovery, PROPOSED 2026-12-24 (Parvathi; for Anooj's review
   with the account discovery PR): a second recorded departure.** It SETS ASIDE
   communities on unmeasured checks too (`contract/community_discovery.yaml`,
   `collect/industry_ai/community_discovery.py`, `scripts/community_branch.py`). No
   model reads a community; code counts and grades, and a person decides.

   1. **S2, from the search answer alone, before any read is paid for:** private,
      quarantined, adult or not English; a name matching `gates.name_patterns` (jobs,
      promo, showcase, adult, against AI, tool round-up, money-making); fewer members
      than `s2.subscriber_floor`, or `s2.tier1_subscriber_floor` for a community whose
      name, title or description names AI and an industry. Not final: a later search
      that finds it again checks it again. A name has no word breaks, so a pattern can
      fire inside another word; the first audit draw found two (r/sunoai as against
      AI, tax communities as money-making), both narrowed the same day.
   2. **S5, after reading its newest posts (`gates`):** junk, removed, one voice, a
      product showcase, too quiet, inactive.
   3. **S6, the grade (`grades`):** only A (AI posts naming one industry, from
      several people on several days) and B (likely, checked by hand) reach To
      review; C (an industry community with little AI) and D (general AI, or short of
      every bar) are set aside with their reasons.

   **Which communities are read is an order and a sample**, never a filter: tier 1
   (AI and an industry named) in order, and `reads.sample_share` of each run's reads
   drawn at random from tier 2, so a tier not read in order still has its yield
   measured. Tiers 3 and 4 are not read; that is a choice recorded in the contract,
   not a measured one. Only communities the current run's search found are read
   (`reads.read_backlog: false`, Parvathi), new or found again.

   What keeps a wrong set-aside visible:

   - Every set-aside keeps its reasons and the counts they were read from, counted
     by step and reason in the run log and on the Discovered accounts page.
   - **The audit list** (`audit.per_step`): each run draws that many of its
     set-asides at S2 and that many after its read, at equal chance within the step.
     A person reads them on the Discovered accounts page (Communities -> Audit) and
     marks each "rightly set aside" or "a genuine community"; the reading is an
     `iai_community_decision` row, counted with its denominator by step, and moves no
     community.
   - **A person verifies or rejects every community on To review**, and may file it
     under another industry. A verified community is added to no list, AI Watch's
     included.

   **No error rate is measured yet**, for any check: the audit readings are how it
   will be. The S2 member floors and the grade bars were set on this pipeline's own
   runs of 21 to 24 Dec 2026, so they are measured in sample only.

9. **A produced value has a named consumer, or a declared reason it has
   none.** Any value this pipeline computes, extracts, pays a model for, or
   persists must either have a reader named at a file and line, or be
   **declared unconsumed** - with its intended reader and why that reader
   cannot read it yet. Never neither. A value with no reader is not
   necessarily waste; a value with no reader *and no statement about it* is
   always a defect, because the next person cannot tell those two apart.

   **Declaration, not deletion.** Three of the four instances below should
   stay: two have real intended readers and one is a field we want and already
   pay for. `contract/column_states.yaml` is the worked example - it declares a
   state for all 340 columns and **150 of them are not currently read**, which
   is a strength rather than a backlog.

   **And it stops at the schema boundary, which is where this rule earns its
   place.** All seven of that file's states describe *columns*. Three of the
   four instances are not columns - a field in an LLM tool schema, a field in
   an API payload, an adapter field dropped before the database - so the audit
   cannot see them, and the most expensive one is the furthest outside it.

   No test can catch this, for the same reason as rules 7 and 8: the absence of
   a reader is not a behaviour, it is a silence, and a suite passing over a
   silence looks exactly like one passing over a correct answer. So it is a
   **reviewer question**: **what reads this, and where - file and line?** If
   the answer is "nothing yet", the follow-up is not "delete it", it is "then
   declare that".

   Four instances, one week, and the shape is what makes it a rule:
   `comparison_target` extracted from a paid model call and dropped before any
   column; `unattributed_reading` published by the API and never rendered -
   **added by the fix for the first shape and creating the second**;
   `specificity_score` written and declared `write_only` with its blocked
   reader named; `quota_exhausted` computed and dropped by name with its fix in
   a numbered PR. The last two are what compliance looks like.

   The cost is of two kinds and they argue differently: unread *information* is
   recoverable whenever a reader is written, unread *spend* is not.
   `comparison_target` is tokens paid on input and output, per thread, on every
   re-run, invisible on any invoice because it is a fraction of a call nobody
   itemises.
   Argument and all four instances in `docs/produced-and-never-consumed.md`.

10. **An identifier is the whole identifier, and a separator is not part of
    it.** Anything used as a grouping key — a slug, an axis name, a benchmark
    — must be copied complete, and must be compared on its characters rather
    than on its punctuation. A prefix is a **different** identifier, and two
    spellings of one name are the **same** one.

    Three failures, one week, all on the metrics pages, and they need
    different fixes — which is why they are one rule rather than three
    patches:

    | | example | where the fix belongs |
    | --- | --- | --- |
    | truncation | `aime` vs `aime-2026` | the extractor, asked |
    | spelling | `exploitbench` vs `exploit-bench` | code, mechanically |
    | real versions | *none — see the test below* | **must never merge** |

    ⚠ **THE THIRD ROW HAS NO EXAMPLE ON PURPOSE, AND THE TEST REPLACES IT.**
    It read `osworld` vs `osworld-2` until 2026-09-23, and that pair is a
    **truncation** on this corpus, not two versions: every row under slug
    `osworld` quotes *"OSWorld 2.0"*, and **0 of 14** rows mentioning OSWorld
    quote it without a `2` and without *"Verified"*. There is no OSWorld v1
    evidence on this board. So the example named a correct merge as the thing
    never to do, and anybody applying it literally reverts that merge — which
    nearly happened on #406, by the person reading the rule.

    **A worked example that a correct merge would fail is worse than no
    example**, because the example is what gets applied and the prose is what
    gets skipped. The replacement is a test rather than a pair:

    > **A prefix and a longer name are the SAME identifier when the longer
    > name appears in the shorter row's own quote, and DIFFERENT when it does
    > not.**

    `aime` passes it — *"97.1% on AIME **2026** math"*, filed under `aime`.
    `osworld` passes it — *"**OSWorld 2.0** latency simulations…"*, filed
    under `osworld`. A genuine v1-against-v2 pair fails it, because the v1
    row's quote says v1.

    ⚠ **A QUOTE THAT NAMES NO BENCHMARK DECIDES NOTHING**, and the row is
    ruled with its siblings under the slug rather than against them. Three
    states, not two: *names it*, *names a different one*, and *names none*.
    Without this clause the test reads an ABSENCE as the definite answer
    "different" — rule 6 inside the rule that replaced a bad example — and
    un-merges a correct merge. The live case is the second `osworld` row,
    whose quote is *"Sol's 65.7 percent in about 75 minutes"*: no benchmark,
    same document and the tail of the same sentence as the row above it,
    correctly merged. A literal reader of the two-state version reverses that,
    which is #406's failure with a different cause.

    ⚠ **THE TEST APPLIES TO A PROPER NOUN, AND NOT TO AN ORDINARY WORD.
    WHERE IT DOES NOT APPLY, THERE IS NO MERGE.** A benchmark, a product, a
    dataset — `OSWorld`, `AIME`, `ExploitBench` — appears in a quote because
    somebody named it. An ordinary English word appears because somebody was
    writing English, and its presence says nothing about which identifier a
    row belongs to.

    **The worked case, measured 2026-09-23 over all 32 candidate pairs:**

        reasoning  ->  reasoning-effort      1 LONG of 80 rows

    One quote among eighty happens to contain the words *"reasoning effort"*,
    and the mechanical test reported SAME — proposing that `reasoning`, an
    80-entry capability slug, is a truncation of `reasoning-effort`, which
    holds two. It is not. The word was in the text because the sentence was
    about reasoning.

    `accuracy`, `speed`, `writing`, `math`, `sql` and `quality` are the same
    shape and are all live slugs. **On any of them the test returns an answer
    and the answer means nothing**, which is worse than returning none — so
    the rule is that it does not apply, rather than that it should be applied
    carefully.

    The line is not always obvious and it does not have to be: **where it is
    unclear whether a slug is a name or a word, the test does not apply, and
    nothing merges.** A missed merge costs a reader one extra heading. A wrong
    one costs the board a figure filed under a benchmark nobody measured it on.

    ⚠ **AND THE TEST IS PER-ROW, NOT PER-SLUG — I WROTE IT AND IT STILL READ AS
    SLUGGABLE.** *"A prefix and a longer name"* sounds like a question about
    two strings, so a reader answers it once for the slug and applies the
    answer to every row under it. Every row carries its own quote, and the
    quote is what decides.

    **What that costs, measured on this corpus:**

        swe-bench  ->  swe-bench-pro        1 row of 39 names it
                                            36 of the 39 name no benchmark
        terminal-bench -> terminal-bench-2-1  row 1 "Terminal Bench 2.1"  MERGE
                                              row 2 "Terminal-Bench"      KEEP

    Answered per slug, the first moves thirty-nine rows — including #368's
    nine different measurements — into `swe-bench-pro` on the strength of one
    quote. The second moves a row whose own quote names the shorter form.
    `judge/store/board_entries.py` has `rule_entry_ids` for exactly this;
    `rule_entries` rules a whole slug and is the wrong instrument here.

    ⚠ **ONE SLUG CAN BE THE LONG SIDE OF ONE PAIR AND THE SHORT SIDE OF
    ANOTHER** at the same time:

        osworld      ->  osworld-2        `osworld-2` is the LONGER name
        osworld-2    ->  osworld-2-0      `osworld-2` is the SHORTER name

    Both are truncations and both merge, in opposite directions, and
    `osworld-verified` fails the test against all three and stays separate.
    Four spellings, three outcomes. A reviewer who decides once that
    *"`osworld-2` is the real name"* and applies it everywhere gets one of
    those two pairs wrong — so the question is asked of a pair of rows, never
    answered for a slug.

    `osworld-2` against `osworld-2-0` is also the pair that defeats both
    mechanisms we have: `spelling_key` folds separators only, so `osworld2`
    and `osworld20` are different keys and the look-alike badge never pairs
    them — correct, since it is what stops `arc-agi` folding into `arc-agi-3`,
    and unhelpful here at the same time.

    **The strings cannot tell you which case you are in.** `aime`/`aime-2026`
    and `osworld`/`osworld-2` are identical in shape and opposite in evidence,
    and the old table presented them as different shapes. That is why the
    third row now carries a test and no pair: any pair put there would be a
    claim about two strings, and the distinction is not in the strings.

    ⚠ **AND TODAY THE TEST CAN ONLY BE APPLIED BY READING.** `axis_verbatim`,
    `subject_verbatim` and `axis_quoted` landed in #392 and are NULL on every
    `board_entry` row, because the writer is unbuilt (#368 item 3). Until it
    runs, this test is a reviewer instruction and not a check — which is the
    second consumer for that column and an argument for it that does not
    depend on the metric pages. #407.

    **The truncation case is not two writers disagreeing.** One model's 97.1%
    was filed under `aime` from the quote *"97.1% on AIME 2026 math"* and
    under `aime-2026` from *"97.1% on AIME 2026"*. The full name is in both
    quotes; the copy stopped at different depths. Both copies pass
    `metric_refusal`'s substring check, because a substring test cannot tell a
    complete name from a prefix.

    **⚠ AND THE MECHANICAL REPAIR IS A TRAP, WHICH IS THE PART WORTH
    REMEMBERING.** `axis_specificity` already detects a name that continues.
    Over the 314 published figures on 2026-09-21 it fired five times and
    **three of the five continuations were the score, not the name**:

        'CyberGym'      ->  'CyberGym 84.5'       84.5% is the result
        'ExploitBench'  ->  'ExploitBench 54.4'   54.4% is the result
        'AIME'          ->  'AIME 2026'           a year, genuinely the name

    Extending the copy automatically would invent three axes named after
    measurements in order to repair two. Telling a year from a score is a
    reading task, so it is **asked of the extractor** (`axis_verbatim`'s
    description, which now says where the name stops) and **reported as a
    weight** here, per rule 8.

    **The spelling case is the opposite: code must do it, because the prompt
    cannot.** The extractor is required to copy the axis character for
    character — that rule is what stops a Terminal-bench figure being filed as
    SWE-bench (#368). Two documents spelling one benchmark two ways therefore
    *must* produce two spellings, and asking the model to normalise would be
    asking it to write something the text does not say. `spelling_key` folds
    separators and nothing else; it left `osworld`/`osworld-2` alone and
    caught `over-thinking`/`overthinking` in a section nobody had looked at.

    **The boundary that keeps this from becoming rule 2's problem**:
    `normalise_slug` refuses to fold `tool-calling` into `function-calling`,
    because that is a judgement about **meaning** and belongs to a person
    through `ruling`. Folding a hyphen is a judgement about **nothing**. The
    day this rule is read as licence for a synonym table it has been
    misunderstood.

11. **A count in prose is a measurement with a date, or it is a defect.** Any
    number written into a comment, a docstring, a refusal message or a README
    must either be **computed where it is shown**, or **stated as a record**:
    what was counted, over what population, on what date. Never a bare present
    tense about state the file does not own.

    **Six instances, and "be more careful" has demonstrably been tried.**
    `CLAUDE.md`'s preflight entry was wrong three times in a row, each
    correction smaller than the last. The fixtures table above said *"ZERO
    seed (verified 2026-08-28)"* while four seeded rows carried 65 claims
    (#382). `weight.py`'s refusal told a reader that carrying `has_conditions`
    *"changes nothing"* when it had come to change 1,005 documents (#384).

    **The fastest instance took thirty-five minutes and was written by someone
    who had spent that morning measuring this exact class.**
    `board_entries.py` shipped `447 stored / 269 shown` at 10:15 on
    2026-09-21; by 10:50 it was `471 / 290`, because a run wrote in between.
    That comment was not decoration — it was the justification for withholding
    at all, so a reader checking whether the trade was still fair got a number
    two runs out of date with nothing to tell them.

    The two honest forms, and they are different:

    - a count the code **can** recompute — compute it, or state none. The
      module holding an open connection can count its own rows.
    - a count from **elsewhere** — date it and name the population, and phrase
      it as a record: *"was 269 of 447 on 2026-09-21"*, not *"269 shown"*.

    No test catches this, for rule 7's reason: a stale number is not a
    behaviour. It is a **reviewer question** — *does this number describe now,
    and what recounts it?* The mechanism for enforcing it in refusal messages
    is being decided on #384.

12. **A fallback that can succeed on a wrong input is not a fallback.** A
    default, a permissive pattern or a silent coercion must fail loudly when
    the thing it is standing in for is wrong. If it can quietly produce a
    plausible result, it is not protecting the code — it is hiding the branch
    where the code is broken.

    **Two instances on one page, both of which passed the suite, passed the
    linter and built clean.**

    `What was measured` shipped **unreadable**. It was styled
    `color: var(--fg, #1f2328)`, and there is no `--fg` in `tokens.css`, so
    every cell fell through to a light-theme fallback on a board whose
    background is `#0C0C0E`. The markup was right, the class was right, the
    text was in the DOM. A `var()` fallback is exactly the branch that runs
    when the name is wrong. `test_a_figure_is_one_measurement.py` now fails on
    any rule naming an undefined custom property, and found five more.

    `_HAS_QUANTITY` was `re.compile(r"\d")` — *is there a digit anywhere?* On
    2026-09-21 it published `'matches or trails Claude Fable 5 and GPT 5.6
    Sol'` as a measurement, because **Fable 5** and **GPT 5.6** contain
    digits. Every modern model name does. The check had been wrong since it
    was written and only became visible when a value arrived whose sole digits
    were a version number (#386).

    The question to ask of any default: **what does this do when I am wrong?**
    If the answer is "produces something that looks fine", it needs to fail
    instead.

## Stack decisions already made - do not relitigate

- Python 3.11+. Postgres plus an object store. `httpx` for fetching.
- Cron plus a jobs table. **No workflow engine, no Kafka, no time-series DB.**
- One adapter class per platform. **Official APIs and public feeds only** -
  no scraping, no paywall circumvention, `robots.txt` respected, identifying
  User-Agent with a contact URL.

  **The one exception: the Benchmarks page (`collect/benchmarks/`, Parvathi,
  2026-10-22; recorded with PR #573).** Published benchmark leaderboards have no
  API or feed, so their public pages are fetched - a plain request, or a headless
  browser for a page built in JavaScript. Its conditions are not settings:

  1. Only the pages listed in `contract/benchmarks/sources.yaml`, each with its
     license and attribution; nothing is crawled or discovered.
  2. `robots.txt` is always asked, for every page a redirect leads to as well;
     there is no switch to turn it off. Identifying User-Agent, as above.
  3. No logins, paywalls, API keys, language models or data-file downloads.
  4. Values are shown exactly as the page prints them, with source, link and
     date (rule 3 holds: ranks are the board's own - printed, its row order
     checked against its scores, or its order by its own sort field).
  5. Every distinct fetched page is kept, content-hash addressed, as the raw
     payload; none is deleted.

  **The second exception: link-preview pictures on the News page
  (`collect/news/preview.py`, anooj, 2026-10-28).** Most news feeds carry no
  picture (TechCrunch, AIWire, OpenAI, OpenRouter, Mistral, TLDR AI: none,
  measured 2026-10-28) and TechCrunch's API is disallowed by its robots.txt, so
  a story whose feed has no picture has its article page asked once for the
  picture its publisher sets for link previews (`og:image`, else
  `twitter:image`). Its conditions are not settings:

  1. Only the article links the feeds in `contract/news_sources.yaml` give,
     only for a story whose feed gave no picture, until it has a final answer:
     a failure that may pass (a timeout, a 5xx, a 429, or a `robots.txt` that
     gave no answer - only an actual refusal is final) is asked again, at most
     `link_preview.max_attempts` times in all, and every outcome is recorded.
     Nothing is crawled or discovered.
  2. `robots.txt` is always asked, for every redirect hop too; identifying
     User-Agent, as above.
  3. Only the page's `<head>` is read - streamed, closed at `</head>`, https
     only for the page and every hop. The article's text is never read, kept
     or shown. Two things are taken from the `<head>`: the picture's LINK (the
     picture is never downloaded - the reader's browser loads it from the
     publisher, as a link preview does), and the page's own DESCRIPTION tag,
     which becomes the story's brief when it is the fuller complete one
     (`summary_source = 'page_description'`; the feed's brief is kept beside
     it, in `feed_summary`).
  4. No logins, paywalls, API keys or language models.
  5. Each `<head>` read is kept in the raw store, content-hash addressed.

  `link_preview.enabled: false` in the contract switches it off as a whole.

  **The third exception, PROPOSED 2026-11-26 (anooj; for Parvathi's review,
  not in force until the PR adding it merges): a reel's audio in the Industry AI lane
  (#679 step 2).** A video post with too few words to judge is "not readable"
  (#676); its content is what is said. Its conditions are not settings:

  1. Only media links the provider's own API response gave, for posts the run
     itself labelled "not readable". Nothing is searched, crawled or
     discovered.
  2. No cookies, logins, API keys, browser, `yt-dlp` or page fetch; a plain
     request with the identifying User-Agent, as above.
  3. Audio only, the first `transcribe.max_seconds`. The video is never
     saved; the audio goes to a temporary folder deleted in the same run
     (`finally`), and never to the raw store, the database or an artifact.
     Only the transcript is stored, cleared after
     `retention.clear_text_after_days` even where the post's caption is kept
     (a "not readable" post under `retention.unread: false`); `''` where there
     was text.
  4. At most `transcribe.max_per_run` posts a run. When more qualify, they are
     taken in turn by platform, then by account within a platform, newest
     first, so no platform or prolific account takes the cap every run. A post
     over the cap is recorded as `over_cap`, never silently skipped.
  5. `robots.txt` is always asked, once a run per media host, with the
     identifying User-Agent, and for every host a redirect leads to as well;
     there is no switch to turn it off. A refusal is recorded as `refused`,
     and that platform's reels stay "not readable".

  `transcribe.enabled: false` in the contract switches it off as a whole.

  ⚠ **WHAT CONDITION 5 LEAVES, checked 2026-11-26:** Instagram's media CDN
  (`*.fbcdn.net`, `*.cdninstagram.com`) and X's video host (`video.twimg.com`)
  answer `User-agent: *` with `Disallow: /`; Reddit's `v.redd.it` allows, and
  Bluesky's `video.bsky.app` has no robots.txt (404). So today this exception
  reaches Reddit and Bluesky video only - 14 of the 90 short-caption videos in
  the 25 Nov pages, and none of Instagram's, which the sample says carry the
  most. The code is held until that changes or the team decides it is worth
  building for those two; the conditions stand either way.

  **The fourth exception, PROPOSED 2026-11-26 (anooj; for Parvathi's review,
  not in force until the PR adding it merges): a "not readable" post's picture
  in the Industry AI lane (#679 step 3).** A picture post with too few words to
  judge is "not readable" (#676); its content is in the picture. Its conditions
  are not settings:

  1. Only picture links the provider's own API response gave, for posts the
     run itself labelled "not readable". Nothing is searched, crawled or
     discovered.
  2. No cookies, logins, API keys, browser or page fetch; a plain request with
     the identifying User-Agent, as above.
  3. The first picture of a post only, at most `ocr.max_bytes`. It goes to a
     temporary folder deleted in the same run (`finally`), and never to the raw
     store, the database or an artifact. Only the text read from it is stored,
     cleared after `retention.clear_text_after_days` even where the post's
     caption is kept; `''` where there was text.
  4. At most `ocr.max_per_run` posts a run. When more qualify, they are taken in
     turn by platform, then by account within a platform, newest first. A post
     over the cap is recorded as `over_cap`, never silently skipped.
  5. `robots.txt` is always asked, once a run per picture host, with the
     identifying User-Agent, and for every host a redirect leads to as well;
     there is no switch to turn it off. A refusal is recorded as `refused`, and
     that post stays "not readable".

  `ocr.enabled: false` in the contract switches it off as a whole. What
  condition 5 left on 2026-11-26: X's `pbs.twimg.com` and Reddit's `i.redd.it`
  and `preview.redd.it` allow `*`, Bluesky's `cdn.bsky.app` has no robots.txt,
  and Instagram's CDN refuses - 252 of the 265 short-caption picture posts in
  the 25 Nov pages.

  **The fifth exception, PROPOSED 2026-12-11 (anooj; for Parvathi's review with
  #743, not in force as a team rule until it merges): a platform's RANKED FEED,
  read through a logged-in browser (`collect/browser_feeds/`).** **It already
  runs, as a local trial on one machine,** from 2026-12-09 by hand and from
  2026-12-11 on that machine's scheduler, under these same conditions.

  No API we hold says what a platform's feed shows an account - what X's "For
  you" puts first, what Reddit's home page surfaces - and that ranking is what
  the keyword searches cannot see. An official route gives a platform's posts
  (Reddit's API home listing, GitHub's received events, dev.to's and
  LessWrong's APIs, a Substack publication's RSS), not the order and mix that
  platform's ranking puts in front of this account, which is what this lane
  studies; so every platform listed reads its signed-in feed page. One trial
  account per platform is opened in a real browser on one machine and its feed
  is read the way a person reads it.

  **It is the first exception with a login, and the first that does not obey
  robots.txt**: x.com and reddit.com answer `User-agent: *` with `Disallow: /`,
  and their terms forbid automated access. anooj accepted that risk
  (2026-12-09), and **the team is not concerned by those terms and directed
  this work to go ahead** (2026-12-11). That is why it is written out here
  rather than refused. anooj has proposed (2026-12-11) that rule 1 (a claim as
  a verbatim quote checked by code), "official APIs only" and "quote +
  attribution + link" bind only the model fetch and its evidence feed, since a
  lane like this takes each post whole and classifies it. **That is a proposed
  revision, not in force** (Parvathi, #743 review): it needs its own PR and
  written argument, and until that merges those rules apply to every lane as
  written. This entry relies on no revision: it is an exception, on its
  conditions, and nothing it reads reaches a reader (condition 6). Its
  conditions are not settings:

  1. Only the platforms and feed addresses in `contract/browser_feeds.yaml`;
     one trial account per platform, named there. A platform's first sessions
     only `capture` its signed-in pages, and its parser is written from them,
     never from a guess at the markup. Nothing is searched, crawled or
     discovered, and no post's own page is opened ("Show more" is expanded in
     place). Three addresses were guessed and each cost a slot or a stop
     (2026-12-10/11); dev.to's, LessWrong's and Quora's have not yet been
     seen on a signed-in page, and nothing in code enforces that they are.
     **PROPOSED 2026-12-15 (anooj; for Parvathi's review with #761, not in
     force until it merges): new accounts from keyword searches**
     (`account_search` in the same contract, `browser_feeds.py
     search-accounts`) run only through the API adapters named there, each
     built through its terms gate, and never in the signed-in browser and
     never on a search page. This sentence's "nothing is searched" is about
     the browser; it is not permission to search from it.
     **SWITCHED OFF 2026-12-16 (anooj, agreed with Parvathi the same day;
     PROPOSED with the PR that sets `account_search.enabled: false`):**
     keyword searches for accounts are the account discovery agent's alone.
     That agent is separate from AI Watch (which collects posts from
     pre-listed accounts and communities and searches no keywords) and is
     under construction. The feeds' account suggestions come from pages the
     signed-in browser already read (`trust:` in the same contract), with no
     API call. Sharing accounts between the lanes and the discovery agent is
     undecided and not built.
  2. A person signs in, in plain Chrome with no automation; the tool never sees
     a password. A person does every act that changes the account (follow,
     like, bookmark, "Not interested", join); the tool reads, and records what
     the person did.
  3. No disguise: no hidden automation flag, random mouse, engagement to look
     human, fingerprint change, IP rotation, challenge solving or second
     account. The User-Agent is the installed Chrome's own with the board's
     identifying string appended, and the locale and time zone are the
     machine's real ones. There is no key that turns any of it on.
  4. A guard with no override paces it: at most 2 sessions a day per account,
     240 minutes between starts, quiet hours, one browser at a time. A
     sign-in page, an error or an empty feed pauses the platform; two stops in
     7 days halt it; only a person lifts either, with a note in their own
     words.
  5. **A platform's objection ends it** (Parvathi, #743 review). A block,
     suspension or verification page, a rate-limit message, or a 403 or 429
     from the feed's own address SWITCHES THE PLATFORM OFF, and `resume`
     cannot lift it: only the team can, by listing that session under
     `stops.objections_cleared` in the contract, in a reviewed change naming
     who agreed. Only a page listed in `stops.sign_in_url_contains` is a
     sign-in rather than an objection; an unlisted one counts as an objection.
     It is never worked around (Medium, 2026-12-10). robots.txt is asked every
     session and its answer recorded beside the posts
     (`robots.on_disallow: record`): a Disallow is recorded, not obeyed.
  6. Post text stays on that machine, outside any repository (`data_dir()`
     refuses one inside), and is deleted after `retention.clear_text_after_days`
     (30); the record keeps ids, positions and labels. Nothing reaches the
     database, a page or a payload. **Nothing read this way reaches a reader
     under this entry:** the feeds are for discovery (which accounts to
     follow, which terms to search, what the platforms surface), and showing a
     browser-read post on a page is a separate change, not this one.
     **PROPOSED 2026-12-21 (anooj; for Parvathi's review, asked for in her
     #811 review; not in force until the PR adding
     `contract/feed_discussions.yaml` merges): that change, for one page.** A
     SELECTED post that a person picks in Admin may reach `/ai-discussions`
     and the home page's rail, either as its platform's official embed (X,
     Reddit), or as a title, author, date and link that code took from that
     post's official source (a Substack publication's RSS feed, GitHub's REST
     API; and, PROPOSED 2026-12-21 with feat/discussions-dailydev, daily.dev's
     Public API with the account holder's token - whose host's robots.txt
     disallows `/public/v1` for every agent, so the reviewer decides whether
     robots.txt governs an authenticated official API; the code does not ask
     it there). Its text, as the browser read it, never reaches a reader, and
     neither does the selection's reason: the browser read chooses WHICH
     posts, never WHAT is shown. A post whose official source does not answer
     is not offered. The rules are `discussions_page` in
     `contract/publication.yaml` and `contract/feed_discussions.yaml`; the
     argument is `docs/proposals/public-latest-discussions.md`.
     **PROPOSED 2026-12-14 (anooj, feat/lane-admin-on-board; not in force
     until it merges):** the lane's admin copy may hold post text on the
     board's database, behind the Admin sign-in and under this retention,
     which the board enforces in the stored row itself, nightly and on every
     read. Its conditions are in the YouTube lane's entry under rule 2.
  7. It runs from that machine's own scheduler, never from GitHub Actions or a
     hosted service.
  8. **Steering has a stopping point.** The person's follows, likes and "Not
     interested" are meant to move a feed toward posts that tie AI to an
     industry. Before 2026-12-12, Tier 1 and Tier 2 together were 21 of 138
     organic posts on X (4 home sessions, 2026-12-09 to 12-11) and 13 of 96 on
     Reddit (3 home sessions, 2026-12-09 to 12-11). Those are the counts after
     every one of those sessions was re-read with `reparse` on 2026-12-11
     under the rules, parser (`browser_feeds.parse/12`) and model names the
     sessions from 2026-12-12 run under (Parvathi, #743 review); the re-read
     changed no count, and neither did a third read on 2026-12-14 with the
     tiers restored as a recorded field (`collect/browser_feeds/tiers.py`).
     **The tiers stay the measure after the selection replaced them as the
     posts' label** (Parvathi, #746 review, 2026-12-14): they are code only,
     so the model whose status steers the account through the review page does
     not also grade the steering. Each platform runs 20 more home sessions
     from 2026-12-12, and a session counts once its Round 3 is answered, with
     no post left to the code-only fallback (`trend` marks the rest `m`): the
     tiers do not depend on who decided, but the statuses that choose the next
     session's suggestions then come from one decider. Steering works there
     if, over its last 6 of those, Tier 1 and 2 together are at least twice
     their share before 2026-12-12 - a platform with fewer than 4 sessions by
     then takes its first 6 of the 20 instead - with every session counted
     under the same rules (`reparse`, then `trend`); if the rules change
     during the 20, the baseline is re-read with them too. If it does not,
     the steering acts stop on that platform and #743's thread says so.
     **The feeds also move on their own** (news, the time of day), and there
     is no unsteered account to compare against: a doubling is the evidence
     agreed to accept, not proof that the steering caused it. (Proposed by
     anooj, 2026-12-11.) Beside the measure, never in its place, `trend` shows
     **industry posts**: SELECTED posts whose own Round 3 user interest is
     `selection.round3_overturn_min_interest` (8) or more, 22 of 138 on X and
     30 of 96 on Reddit on the same sessions. It is a model-based figure, and
     no code checks that score for being right.

  A post's first picture may be read by Tesseract in shadow, under the fourth
  exception's conditions 2, 3 and 5 (a plain request, robots.txt asked for
  every host); it changes no status and no tier. Its model callers are rule 2
  entries: the selection, whose answer is each post's status, and Jev, in
  shadow.
  `enabled: false` on a platform in the contract switches it off.

  **The sixth exception, PROPOSED 2026-12-14 (anooj; for Parvathi's review
  with the PR adding `youtube_lane/`, not in force until it merges): the
  YouTube lane's sources.** The lane is the team's YouTube system
  (`youtube_lane/`), and it reads YouTube in two ways that this rule does not
  allow on its own.

  1. **RapidAPI's YT-API** (`yt-api.p.rapidapi.com`, on the team's
     subscription, since 2026-12-11). It is a third-party API, not YouTube's
     own. It answers search, channel pages, video details and captions. Each
     call is a row in the lane's `rapidapi_call_log`, and its quota reading
     goes to the board's RapidAPI meters as meter `youtube`, beside Reddit
     and X in Admin -> API usage (`collect/usage.py`). That reading goes to
     the machine's `var/rapidapi-quota.json` always, and to the shared
     `rapidapi_quota` tables only where `BOARD_TELEMETRY_DATABASE_URL` names
     the board's database. Never through the lane's own `DATABASE_URL`, which
     is the lane's database. YouTube's official Data
     API is kept as the backup (`YT_DATA_SOURCE=official`,
     `src/services/official_api_bridge.py`).
  2. **YouTube signed in, in the installed Chrome**
     (`PLAYWRIGHT_CHANNEL=chrome`).
     This covers the Home feed, the subscriptions feed, chip rotation and
     channel history. It follows the fifth exception's conditions 2 and 3:
     - A person signs in, in plain Chrome (`port/youtube_login.py`).
     - The team's automation-hiding flag and its methods that imitate a
       person are removed.
     - The profile is outside every repository.
     - It takes the browser feeds' lock, so one browser runs at a time
       (`src/shared_browser.py`). A sign-in wall or an error pauses YouTube
       until a person resumes it with a note.

  Conditions, which are not settings:

  1. **No scheduled run.** Every browser job and every model step is off in
     the scheduler (`ENABLE_*_CRON=false`, `CHIP_ROTATION_ENABLED=false`) and
     runs only by hand (`port/run_job.py`). The lane API starts through
     `port/serve_read_only.py`, which runs no job.
  2. **No direct page fetch.** Caption tiers 2 and 3 (youtube-transcript-api,
     and the same with a signed-in cookie file) are held behind
     `SRT_DIRECT_YOUTUBE=false`. yt-dlp, audio download and transcription
     are not ported. `port/outbound_check.py` fails on any browser
     User-Agent, cookie file, yt-dlp or youtube.com fetch that
     `port/outbound_allowlist.txt` has not reviewed.
  3. **Captions and audio never enter a repository.** `downloads/` is
     gitignored.
  4. **YouTube's objection ends it**, as the fifth exception's condition 5
     says for the feeds. Every collector checks each page it opens
     (`src/shared_browser.py`, `check_page`). The rules are in
     `youtube_lane/config/browser_stops.yaml`: a 403 or 429, a block address,
     a bot-check or "unusual traffic" phrase in the visible text, or a
     captcha element. Any of these switches YouTube off at once, closes the
     browser, and is never retried. `resume` cannot lift it: only the team
     can, by listing that session under `objections_cleared` in that file, in
     a reviewed change. A sign-in address only pauses.

  5. **A daily cap and robots.txt, before Chrome opens.** At most
     `sessions_per_day` (2) YouTube sessions start on one local date. Before
     Chrome opens, robots.txt is asked about the job's own pages, through the
     board's `RobotsGate` with the board's identifying `USER_AGENT`; every
     youtube.com page the collector then opens is asked too, and the answers
     stay on the session record. **YouTube OBEYS robots.txt**
     (`on_disallow: stop`), where the feeds only record it: a Disallow
     refuses the run, or pauses YouTube when it meets a later page. On
     2026-12-14 robots.txt allowed every page the lane opens. Both settings
     are in `youtube_lane/config/browser_stops.yaml`.

  **What it does NOT yet meet, compared with the fifth exception.** **No
  schedule may be turned on (condition 1) until all three of robots.txt, a
  daily cap and an identifying User-Agent exist, and until the gap below is
  closed too.** The first two exist (condition 5); these do not:
  - **The browser's User-Agent** is Chrome's own, without the board's
    identifying string. robots.txt is asked with that string, but the pages
    themselves are not.
  - **No minimum gap between sessions and no quiet hours.**

  Anything else that wants to scrape needs its own recorded exception here.
- The evidence pipeline is a **nightly batch**. The answer path reads a
  materialised view and never touches the pipeline.
- Published content is *quote + attribution + link*, never full text.

## Conventions

- **MERGE WITH A MERGE COMMIT. NEVER `--squash`, NEVER `--rebase`.**

  ```
  gh pr merge <n> --merge --delete-branch      yes
  gh pr merge <n> --squash                     no - see below
  ```

  A squash rewrites the head commit, so the PR's `headRefOid` is no longer an
  ancestor of `main`. `Merged PRs reached main` compares exactly that, and it
  is the check that exists because four PRs once merged into base branches that
  never reached `main` and nobody noticed for weeks.

  **A squash turns that check red and it does not self-heal.** The check reports
  the whole set on every run, so ONE squashed PR fails every later run and names
  only itself - #405 and #410 were ordinary merge commits and their runs failed
  too, pointing at #404. **A check that is red for a benign reason stops being
  read**, which costs more than the case it was built to catch.

  Measured 2026-09-23: three squash merges in one morning (#404, #414, #416),
  two of them an hour after somebody had cleared the list for the first. The
  only repair is a hand-verified entry in `SQUASHED_ONTO_MAIN` per PR, proving
  base, merge-commit ancestry and patch equality - which is real work to undo a
  keystroke.

  ⚠ **AND `--squash-tolerant` IS NOT THE FIX**, though the checker offers it.
  It compares `mergeCommit` instead, and it cannot tell a squash onto `main`
  from a squash of a base branch that never reached `main` - **the second is
  the defect the whole check exists for.** Turning it on globally would make
  the check quiet and useless.

  ⚠ **AND DO NOT MERGE TWO PRs IN THE SAME MINUTE.** They land in one CI
  concurrency group and the second cancels the first, so `main` keeps a
  `cancelled` CI result for a commit that was never tested on `main`. #414 and
  #416 went in thirteen seconds apart on 2026-09-23 and #414's run was
  cancelled. Wait for the first to go green.

- **A RED CHECK IS `UNSTABLE`, NOT `DIRTY`, UNTIL `gh` SAYS OTHERWISE.** Read
  the state before reading the X. Three times in a row a red PR was described as
  having conflicts and had none — #300, #301's sibling, #310 and #300 again:

  ```
  gh pr view <n> --json mergeable,mergeStateStatus --jq '.mergeable+" / "+.mergeStateStatus'

    MERGEABLE / UNSTABLE   a CHECK is failing. Nothing to resolve.
    CONFLICTING / DIRTY    a real conflict. Rebase.
  ```

  Only ONE of those four was a genuine conflict (#301, against #299's rewrite of
  the same file). **The cost each time is a rebase nobody needed** — and on a
  shared file like `contract/sources.yaml` an unnecessary rebase is not free,
  because it invites resolving a conflict that was never there.

  The tell is cheap and it is one command. `UNSTABLE` means go read the failing
  job; `DIRTY` means go rebase. And when it IS `DIRTY`, check whether the branch
  even touches the contested file before assuming the worst: #300 was assumed to
  clash with `contract/sources.yaml` and does not touch it at all.

- **A CHECK IS SCOPED TO WHAT CI RUNS, NEVER TO WHAT LOOKS RELATED.** This has
  now produced a wrong "it passes" claim twice in one day, on two different
  checks, and the second happened after the first was understood.

  ```
  ruff    #294 and #295 both failed Lint while reporting green locally, because
          `ruff check .` over the whole tree is noisy with untracked probe
          scripts and the real answer was
              ruff check $(git diff --name-only origin/main HEAD | grep '\.py$')

  pytest  #310 reported "737 tests pass" from a HAND-PICKED list of files.
          CI ran 3,473 and found 8 failures. Six were in `test_blog_fetch.py`,
          which needs no database and was simply never run - it did not look
          related to a change in `collect/adapters/basis.py`, and it exercises
          that path through two indirections.
  ```

  **The two share a cause and it is not haste.** A scope chosen by judgement
  answers "did the thing I was thinking about break", and CI answers "did
  anything break". Those differ exactly where the change had a consequence
  nobody predicted - which is the only case worth running a suite for.

  So: **scope ruff to the diff, and scope pytest to everything.** The local
  obstacle is that ~29 test files need Postgres and HANG rather than skip when
  it is absent, so an unscoped run looks like a hang rather than a result.

  **START THE DATABASE. DO NOT BUILD AN EXCLUSION LIST.**
  `.\scripts\dev-postgres.ps1` — it is already provisioned on most machines
  here, port 5433, `docs/dev-database.md`. Then `pytest tests` with no
  `--ignore` at all, which is the only run that answers "did anything break".

  **THE EXCLUSION GREP MISSED A FILE, WHICH IS THE THIRD INSTANCE OF THIS
  ENTRY'S OWN LESSON.** The documented discovery command was
  `grep -rln "def conn\|TEST_DATABASE_URL\|psycopg.connect" tests/`, and on
  2026-09-22 it returned 27 files and **not** `tests/test_column_states.py`,
  which needs Postgres as much as any of them. That file contains none of the
  three patterns: its fixture is not named `conn`, it never says
  `psycopg.connect`, and it reaches the database through
  `from collect.db import apply_schema, connect`. So a run scoped by that grep
  reported a clean suite while erroring on four tests it had not excluded and
  could not have found.

  If a list is unavoidable, this one is wider and still not a guarantee:

  ```
  grep -rlnE "def conn|TEST_DATABASE_URL|psycopg\.connect|[^.]\bconnect\(|apply_schema|assert_disposable" tests/ --include=*.py
  ```

  It finds 29 including `test_column_states.py`. **It is still a workaround**,
  and the reason to keep the sentence above it is that the next file will reach
  Postgres through a fourth spelling nobody grepped for. A list that has been
  wrong once is evidence about the method, not about the pattern.

  Say which scope a claim came from. "737 tests pass" and "CI is green" are
  different statements and only one of them is about the branch.

- **EVERY PAGE GOES IN THE PRIVATE SITEMAP, IN THE SAME CHANGE** (the team,
  2026-12-01). A new route, a new kind of generated content or a new page
  family is added to `judge/internal_sitemap.py` (`ROUTES`, and `STATIC` or
  `FAMILIES`) with its real change date, or excluded there with a reason. The
  team reviews the site through `GET /api/internal-sitemap`; a page missing from
  it is a page nobody approves. `tests/test_internal_sitemap.py` fails on a
  route in `web/src/App.jsx` that `ROUTES` does not name. Not the public
  `/sitemap.xml`, which is build-time and off while the site is closed.

- Every derived row carries `pipeline_version`, so any scoring change is
  fully re-runnable and diffable.
- Raw payloads are immutable and content-hash addressed. Reprocess from there
  rather than re-fetching.
- Seeded and hand-curated rows carry `provenance`, and **every write path
  refuses them outside `development`**. `collect/registry/assertions.py` holds
  the four checks; `collect/ops/preflight.py` runs them; two callers invoke it.

  ```
  collect/ops/chain.py    stage 1 of the nightly chain, before anything writes
  collect/cli.py:_gate    on WRITE commands only - db init, db migrate,
                          registry load-seed, registry recompute-window
  ```

  **Both are wired, since 2026-08-18.** `collect/ops/preflight.py` calls them
  and `collect/cli.py` runs `preflight()` before a command touches a database.
  Issue #27 is closed. A check whose input is absent is **skipped and named**
  rather than counted as a pass, so "no connection supplied" cannot read as
  "the fixture check passed".

  E1 found the real defect while wiring it, and it was not a broken check: two
  commands had never acquired one. `registry load-seed` - the command that
  *creates* the fixture - opened a transaction without gating, so
  `assert_no_fixtures` could only ever report seeded rows some other path had
  already written. `recompute-window`, the sole writer of `in_window`, was
  gated inside the nightly chain and unguarded when run by hand: guarded by the
  schedule rather than by the code. The guard is now an **AST test over
  `cli.py`** - any command opening a `transaction()` without `_gate` fails, and
  read-only commands must be listed explicitly so an unclassified one fails
  rather than running unguarded. A behavioural test over existing commands
  cannot see a path that never had a check.

  `assert_terms_reviewed()` was already wired -
  `collect/adapters/blog/fetch.py` and `scripts/harvest_github.py`.

  `assert_no_fixtures()` reads three tables: `model_version.provenance = 'seed'`,
  `cell.provenance = 'hand_curated'`, and
  `reported_context.provenance = 'hand_seeded'`. The third is FR-31's protection
  and the one worth naming, because `reported_low` is a hard filter: a wrong
  `cell` renders as a phrase somebody can argue with, a wrong `reported_low`
  renders as an absence, and nobody audits a model that was never in the list.
  Verified firing against a real database, not only present in the source.

  **This entry has now been wrong three times and each correction was smaller
  than the last.** It said "Production asserts on startup that none are
  present" for weeks; the first correction said the check was "called from the
  loaders and from tests", which was also wrong, because the three apparent
  call sites in `collect/` were a docstring and two comments; the second
  correction counted them and said neither had a caller, which was true when
  written and stopped being true the day #27 closed. The lesson is not to write
  more carefully - all three were written carefully - it is that a claim about
  wiring goes stale silently, so this entry is the one to re-check rather than
  re-read.
- Estimates are labelled as estimates, **and an estimate carries its
  population** (rule 7). Triage survival is ~10-15% *of documents retrieved
  from the sources we sweep* - never "of Reddit", which we do not sample.
  Output verbosity and retry rate are figures to calibrate, not
  specifications.
- **Writing to the shared staging DB is coordinated.** Evidence writes are
  append-only (`ON CONFLICT DO NOTHING`); never a global rebuild against
  staging. Migrations apply **once, in order, by whoever merges the migration
  PR, immediately after merge, and announced the same day** - check the ledger
  first, because it got out of step TWICE. Before a staging write session, say
  so, so two of us are not writing the same afternoon.

  **A MIGRATION PR'S BODY MUST SAY WHO RUNS IT, AND WHEN.** Merging ships the
  FILE; a person runs the runner. The writer that needs the new column ships as
  CODE and takes effect the moment anyone pulls - so between the merge and the
  migrate, every other machine holds a writer for a schema it does not have.

  That gap is not theoretical. #260 merged at 11:16Z on 2026-09-11 with the
  `board_entry.model_scope` column, its migration and its writer. The writer
  reached the other machine on a pull; the migration reached it as a file
  nobody had run; E5 died on *"column model_scope of relation board_entry does
  not exist"* and spent three extract calls doing it. Applied 13:13Z.

  **The sentence that caused it was in the PR body**: *"the migration is the
  only pending one and the ledger is clean, so it applies on merge."* It does
  not apply on merge. Nor does *"lands with this"*, nor *"will apply"* - all
  three read as **no action required**, which is why the PR template now names
  them and refuses them by name rather than asking for care.

  **WHEN THE RUNNER IS BLOCKED AND A MIGRATION HAS TO GO IN NOW.** This has
  happened twice and both times the runner was routed around:
  `20260910T1300_claim_capability_key_nullable.sql` applied by hand to unblock
  an E5 foreign-key violation, and `20260911T1000_shared_telemetry.sql` the
  next day. Neither reached `schema_migration`, because nothing asked it to.

  The runner refusing everything on one mismatch is the guard working. But a
  guard that blocks all traffic until somebody investigates is a guard people
  step around under pressure, and then the ledger is wronger than before - so
  **hand-application is ALLOWED and recording it is NOT OPTIONAL**:

    1. Apply the SQL and INSERT the ledger row **in one transaction**. If the
       DDL commits and the row does not, you have created exactly the state
       this rule exists to prevent.
    2. The hash comes from `collect.migrate.content_hash` on the file, never
       typed by hand and never copied from another row.
    3. `applied_at` is when it was APPLIED. `schema_migration` has no
       `recorded_at`, so a backfilled row cannot carry both facts - say in the
       commit message that the timestamp was reconstructed and from what. That
       is weaker than an observed one and the weakness should be visible.
    4. Announce it the same day, like any other migration.

  **RESOLVING A MISMATCH IS AN INVESTIGATION, NOT A RE-HASH.** A stored hash
  that matches no encoding of the file on disk usually means the file was
  applied from a draft and revised before commit - `git log --follow` showing a
  single commit does not rule that out, it is the signature of it. Before
  re-hashing:

    - Search the whole object database, not the file's history:
      `git cat-file --batch-all-objects` and hash every plausible blob. A
      recovered draft turns a judgement call into a diff.
    - If it is unrecoverable, verify the migration's STATEMENTS against the
      live schema instead of its text - each `WHERE` clause as a `SELECT
      count(*)`, and any post-condition the file asserts. A migration whose
      statements would change zero rows and raise nothing is safe to re-hash
      whatever its prose used to say.
    - Say which of the two you did. **Never re-hash on the grounds that it is
      probably fine** - the hash is the only thing standing between a revised
      migration and a database nobody can reason about.

  Worked example, 2026-09-11: 132 of 160 lines were comment, the two `UPDATE`s
  were idempotent by their own `NOT LIKE` guards, all four predicates counted
  zero, and 99 candidate blobs in the object database hashed to none of it.
- **A commit pushed to a branch whose PR has closed is invisible to everyone,
  including whoever pushed it.** Twice now, and the second was three minutes
  after the merge:

  ```
  f986e0e  feat/column-state-manifest    #166 merged 12:50, pushed 12:53
  0e026e8  fix/column-audit-web-scan…    #207 merged 08:39Z, pushed later
  ```

  **Nothing observes that push.** CI is `on: push: branches: [main]` plus
  `on: pull_request`, so a push to a feature branch with no open PR triggers
  **zero workflow runs** - no run, no notification, no review, no red build.
  Both of these surfaced in a branch audit weeks later, not from any signal.

  **Something CAN signal it, and only in one place.** A `pre-push` hook is the
  only moment anything knows both facts at once - that you are pushing, and that
  `gh pr list --head <branch> --state open` is empty while the branch is ahead of
  `main`. It must warn and never block: it needs `gh` auth and the network, and a
  hook that fails offline would be worse than the defect. No hooks are installed
  or shipped here today, so until one is, the rule is the rule:

  **Before pushing to a branch you did not just create, check whether its PR is
  still open.** `gh pr list --head "$(git branch --show-current)"` answers it.
  Writing this down rather than trusting the habit, because both instances were
  a follow-up commit written *because a review comment asked for it* - the moment
  you are most sure the PR is open is right after it closed.

  **⚠ THIRD INSTANCE, 2026-09-21, AND THE CHECK WAS RUN. That is the part worth
  adding.** `7ea2798` pushed to `feat/fixture-exposure-gate` after #383 merged
  at 08:40; two measurement scripts, invisible on `main`, found only by a sweep
  hours later. The command above WAS run first, and it printed nothing, and the
  nothing was read as clearance.

  ```
  gh pr list --head "$(git branch --show-current)" --state open ...
      prints a number   the PR is open, push
      PRINTS NOTHING    there is no open PR. STOP. This is the warning.
  ```

  An empty result is the failure signal and it looks exactly like a clean
  check - same silence, opposite meaning, and the two-command form makes it
  worse by putting the push on the same line with `&&`. So the rule is no
  longer "run the check"; it is **read the empty result as a refusal**, and
  prefer a form that cannot be misread:

  ```
  gh pr list --head "$(git branch --show-current)" --state open --json number \
    --jq 'if length == 0 then error("no open PR for this branch") else .[0].number end'
  ```

  Same family as the `UNSTABLE`/`DIRTY` entry above and as rule 4: an absence
  that reads as a pass. The two earlier instances were a habit not followed;
  this one was the habit followed and the output misread, which no amount of
  remembering to run it would have caught.

## Build fixtures currently in place

Load-bearing during the build and poisonous afterwards.

| Fixture | Purpose | Removed |
|---|---|---|
| `contract/seed_models.yaml` | 10 hardcoded models so work starts without the registry poller | When OpenRouter polling lands |

**The shared database carries NO `provenance='seed'` row.** The four that did
are now `unpolled`, which is what they always were (#382, below). That is
stated as a rule rather than a count, because this row has already been wrong
in both directions — read it with
`SELECT provenance, count(*) FROM model_version GROUP BY 1`. The file has NOT
been removed, because code
still references it (the seed loader, and `scripts/fetch_model.py`'s alias
fallback), so a fresh or local DB can still be seeded. A fixture nobody loaded
looks identical from the file to a fixture nobody removed, which is why this
row names the query rather than only the trigger.

⚠ **THE FOUR WERE NOT FIXTURES, AND THAT WAS THE DEFECT.** Kept in the past
tense as a record of what happened, not as a statement about the database
today. This line read "ZERO
`seed` (verified 2026-08-28)" until 2026-09-21, and went stale on 09-15 and
again on 09-17 when Recraft V4.1 Pro, ElevenLabs v3, Qwen3.5 Omni Flash and
Gemini 3.8 Flash were seated by `3e1c343` and `dc45b47`. They are real models
OpenRouter does not list and never will, hand-entered so the board can link
them; every one of the 65 claims traces to a harvested document with a real
quote. Nothing about them is a build fixture.

`provenance` allowed only `seed|polled`, so there was no value for
"hand-entered and never going to be polled" - the third state got labelled with
the word that means fixture, and `assert_no_fixtures` then refused it correctly
by its own definition and wrongly by intent. Three contract files fed that one
value (`seed_models.yaml`, `unpolled_models.yaml`, `awaiting_poll_models.yaml`),
each added to dodge a load refusal rather than to mean something different.

**`unpolled` is the third value, and both steps have landed.** The CHECK, the
loader and the guard shipped as code, and the migration has been run:
`provenance` on this database is now `polled` and `unpolled` with **no `seed`
row at all**, so `assert_no_fixtures` refuses nothing it should permit.

⚠ **DO NOT REPLACE THAT WITH A COUNT.** This row has now been wrong in BOTH
directions — it claimed zero seeded rows while four existed, and it would
claim four while zero exist. The state is a property of the database, not of
this file, and the query is one line:

```sql
SELECT provenance, count(*) FROM model_version GROUP BY 1;
```

What this file owns is the *rule*: `seed` means build fixture and nothing
else, `unpolled` means hand-entered and never going to be polled, and a model
that is real but unlistable must never be labelled with the word that means
fixture.

```
20260923T0500_model_version_unpolled_provenance.sql
```

⚠ **UNTIL THAT MIGRATION IS APPLIED TO A GIVEN DATABASE, THE WRITER IS AHEAD OF
THE SCHEMA THERE.** `scripts/load_unpolled_models.py` now writes
`provenance='unpolled'`, and against an un-migrated database that is a
`CHECK` violation rather than a mislabelled row - the #260 shape, where the
writer reached another machine on a pull and the migration reached it as a file
nobody had run. Pull, then migrate, then load.

**Do not read `provenance='seed'` as "this row is a fixture" on a database that
has not been migrated.** After it has, `seed` means fixture again and
`assert_no_fixtures` is unchanged in code and stricter in intent - it always
queried `seed` exactly, which is why it needed no edit.

`fixtures/hand_cells.yaml` was listed here until the Ask box was parked and the
file deleted. The section documenting our guard against stale fixtures had gone
stale itself, which is the joke writing itself and the reason this table lists
what exists rather than what was planned.
