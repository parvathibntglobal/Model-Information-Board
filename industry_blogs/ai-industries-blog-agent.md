# AI in Industries: blog writer agent — plan, rules and prompts

**What this is.** A plan for the agent that will write the "AI in Industries" blogs on the Model Information Board. It covers one industry at a time: retail and e-commerce, healthcare and life sciences, and later finance and the others. The document sets out the agent's point of view, language, templates, headlines and hooks. It also gives the full pipeline from database to published page, and the prompt for the **blog writer**. Covers and figures are drawn by code, not by an image model (§10).


**Status (updated 2026-12-08).** The agent is still a plan; nothing here calls a model automatically, and every agent run that calls a paid model needs a go-ahead first. What exists is the **manual version of the same pipeline**: stories are written by hand in Claude Code from the shared database's Industry AI posts, checked by scripts, stored `pending` in `industry_blog_post` and approved by a person in Admin. **56 stories across 8 industries are stored, pending approval, as of 2026-12-08** (all 56 were moved back to waiting that day; Retail 12, Healthcare 10, Finance 7, Hospitality 6, Marketing 6, Education & Research 6, Legal 5, Data & Analytics 4). Everything below that says "today" describes that manual process; everything else is the plan for automating it.

**The writing standard is `industry_blogs/WRITING.md` in the repo.** It is the single source of the rules for prose, headlines, choosing posts and the final read, for the manual process and for this agent alike. It also holds **the story template** (every part a story has) and **the brief for the writer** (the instruction each story starts from today, and the agent's prompt later; §9 is the fuller plan for that prompt). Where this plan and WRITING.md differ, WRITING.md wins, and this plan should be corrected.

**This plan lives in the repo beside WRITING.md** (Parvathi, 2026-12-08; it was kept outside the repo from 2026-12-04). The harvesting side (how Industry AI posts are collected) is a separate plan, `industry-ai-agent-plan.md`, still kept outside the repo.

---

## 1. What the agent does, in one paragraph

**Today, by hand:** one industry at a time, 4 to 12 stories per industry, each in a different format, drafted in Claude Code, checked by scripts and approved in Admin. **Planned, automated:** each week, for every industry, the agent tries to write one story in every format. It skips a format only when the week's kept posts don't hold enough evidence for it (§5.1). For each story it builds a research pack from 4 to 10 sources. It writes a draft in the board's reported style, in its own words, with X and Reddit posts embedded and other sources numbered. Code then checks the draft and sends back any failures to fix. Code draws a Kite-style cover and one figure (§10). The finished draft waits in Admin → AI in industries blogs, and a person approves, rejects or moves it back. Nothing is published without that approval.

---

## 2. Lessons from writing 56 stories

These lessons shape every rule below. Every count in this section is as of 2026-12-08. The first block came from the 22 demo stories (Retail, Healthcare); the second from the 34 written and revised between 2026-12-02 and 2026-12-04 (Finance, Marketing, Hospitality, Data & Analytics, Legal, Education & Research, and the rewrite of the first 22).

| What we saw | What the agent must do |
|---|---|
| dev.to and Hacker News bodies in the DB are often only a title and a teaser. | Report only what the stored text says. Never describe "the article" beyond its title and opening. If the story needs more, mark the source as **thin** in the pack and lean on fuller sources. |
| GitHub issues are the richest source: specs, checklists, failure lists, real design choices. | Rank long, specific GitHub issues highly for tutorials, field guides and explainers. Describe them as "an open project planned / found / fixed", never as finished products. |
| Many high-engagement X posts are launch promos or campaign posts for one product. | Use at most one promo post per product, and say in the text that it is the maker's own description. Prefer posts from users, practitioners and critics. |
| Some X posts are replies (starting "@someone ...") or jokes. | A reply or joke may be embedded only when it stands alone, and the text must frame it as an opinion or as satire. |
| The shared render code carried retail wording into healthcare. | Every reader-facing label comes from the industry profile (§4), never from the template. |
| A guessed pronoun crept into drafts ("His warning" for a named physician; "he" for an economist whose post states none). | Use the pronoun the source itself uses, or none. Default to "they", the person's name or their role. Checked again on every recheck: it recurred in 3 of 8 industries. |
| First drafts said more than some posts did: "widely shared", "a busy thread" (14 replies), "dozens of replies" (33), "a hospital" for a family practice, "a frontier model" when no model was named. | Every adjective about a source's reach or setting must match the stored data. State reply counts exactly ("drew 33 replies") or not at all. The alignment check (§8, check 9) covers embeds. |
| **Invented reactions.** "Nobody in the thread had a settled answer", "the thread's sceptics asked..." - written about replies nobody had read. | Never describe the replies to a post; only the post itself is in the pack. |
| **Claims taken from X or Reddit posts that were not embedded.** | A claim from an X or Reddit post requires that post's embed in the story. If it is not embedded, the claim goes. |
| **Attribution blur.** A post quoting an expert and then adding its own view was written as if the expert said both (Gelbart on patents). | Split the quoted person's words from the poster's own comment. |
| **Overstated scope**: "for most small practices", "the caveat everyone shares", "self-represented people are now the heaviest users" (true of one county). | Scope every generalisation to the sources: "the lawyers in this guide", "in Santa Clara". |
| **Misread sources** when the excerpt was cut: a satire's punchline and a trading post recast as business forecasting were missed because the dump was capped at 1,900 characters. | Read the full stored text of every embedded or cited post before writing a sentence about it. Never judge a claim from a truncated excerpt. |
| Copied runs of 6-11 words from a source slipped into bodies and, more often, into captions and deks. | No run of more than 5 consecutive words shared with any embedded or cited source, captions, title and dek included (checked by `runs2.py` today). |
| Ten headlines opening the same way read like a template; later, 4 of 7 Finance titles, 4 of 5 Legal and 5 of 6 Education titles shared one "Sentence. Sentence." shape. | No two titles in one industry share a shape or an approach (WRITING.md "Headlines"). Compare the industry's titles side by side before storing. |
| Number-heavy titles ("Six bots, zero staff, one viral shop"), fragments that need their accent to make sense ("Half off might sell to a person."), hooks that repeat the title. | At most one number in a title; a title must make sense alone; the hook never repeats it (WRITING.md). |
| **Four habits that made the stories read machine-made**: every story ending on "what to watch"; the same layout (6-8 embeds evenly spaced); length creeping past 1,300 words; old-style covers. | At most one "what to watch" ending per industry; vary embed counts and placement; cut 15-20% after the first draft (about 700-1,100 words); Kite covers and figures. |
| AI vocabulary and tics ("here is how", "the point", "worth noting", "useful", "that is the", colon reveals) and even sentence lengths. | An audit (`slop.py` today) counts AI vocabulary, tics and sentence-length spread per story; the writer rewrites flagged lines. A warning, not a gate. |
| Two debates in different industries used the same heading set ("The case that...", "The verdict"). | Two stories of the same format never reuse a heading set (WRITING.md). |
| Most X posts in a pool are never read when stories are picked from keyword samples; good themes were found only in the "unassigned" bin (metric definitions in D&A, the UKRI grant item in Education). | Assign every pool post to a topic or to "unassigned", and read the unassigned bin's most-engaged posts before choosing stories (§6.2). |

## 3. Point of view and voice

**Point of view: a trade journalist with a researcher's discipline.**

- **Journalist:** we report what practitioners, companies, studies and critics said, as you would tell a colleague. We write for the people who work in the industry, not for engineers.
- **Researcher:** every reported fact has a source, and nothing is invented. Our own view comes after the reporting, marked as "we", with a reason.
- **Fair:** where views differ, we show at least two. We disagree with claims, never with people. We do not guess at what a company intended.
- **Useful:** every story ends with something the reader can do: a checklist, a question to ask a vendor or a test to run.
- **Careful in high-stakes fields:** healthcare, finance and legal stories carry the line "Nothing here is medical / financial / legal advice". They never recommend a treatment, product or investment.

**Voice:** warm, direct, plain and a little wry. A knowledgeable friend, not a press release or a lab report.

### 3.1 Language rules

WRITING.md is the standard; the list below is the agent's summary of it. Code-checked limits will live in one versioned file when the checks move into `scripts/industry_blogs.py check` (§8).

- **Own words.** No run of more than 5 consecutive words shared with any embedded or cited source, in the body, captions, title or dek. No partial quotes.
- **Short sentences.** Average 16 words or fewer (the demos ran at 11–12, which read better). No sentence over 25 words. One idea per sentence. Keep at least one short sentence (8 words or fewer) in most paragraphs, for rhythm.
- **Short paragraphs.** Six sentences at most; two to four is the norm.
- **Plain words.** Explain each industry term in a clause the first time it appears: "prior authorisation, the insurer's approval before treatment".
- **Active voice.** "The clinic masked names in its logs", not "names were masked".
- **Figures as digits, only from sources.** No new arithmetic, no "doubled" unless a source says it.
- **No vague counts.** Never "many users", "dozens of posts", "widely shared". A post's own engagement may be stated exactly from the stored data ("drew 61 replies", "saved more than 400 times"). The public cards carry no source count (removed 2026-12-04); the signed-in Blogs tab does (§12).
- **No talk about the inputs.** Never write "according to the sources", "the posts show", "the data set" or "the pack".
- **No handles, subreddits or links in the text.** Embeds and the reference list carry them.
- **Word caps:** "whether", "rather" and "while" at most 2 each per post; "however" at most 1; never "ultimately", "notably", "crucially" or "moreover". Avoid set phrases such as "it is worth noting", "when it comes to", "game-changer", "revolutionise", "unlock", "delve".
- **Pronouns:** never inferred from a name. Use the source's own pronoun, or "they", or the role ("the founder", "the physician").
- **Spelling:** British spelling, as in the existing posts ("organise", "behaviour"); "program" for an academic or software program, consistently within a story.
- **Length:** about 700-1,100 words; a field guide about 700-900. Cut 15-20% after the first draft. Nothing passes about 1,100 unless the material needs it.
- **Rhythm:** vary sentence and paragraph length; the audit measures the spread.
- **Endings:** vary them across an industry: an implication, a recommendation, an open question, a verdict or a scene that returns to the opening. At most one "what to watch" ending per industry.
- **Label weak sources** in the text: a vendor's own figures, a self-reported result, a preprint, one poster's estimate, a promotional post.

### 3.2 Attribution phrasing

| Source | How the text credits it | How it appears |
|---|---|---|
| X post | "An X post described ...", "One founder on X ..." | Embedded card, one-sentence caption in our words. Never quoted, never in references. |
| Reddit post | "A Reddit post listed ...", "A family doctor on Reddit ..." | Embedded, with a caption. Never quoted, never in references. |
| GitHub issue | "One open project planned ...", "A contributor to an open-source tool found ..." | Numbered reference. |
| Bluesky post | "According to a Bluesky post ..." | Numbered reference (no embed path yet). |
| Hacker News | "A story shared on Hacker News reported ..." | Numbered reference. |
| dev.to | "A dev.to post walked through ...", "A dev.to series argued ..." | Numbered reference. |
| Company page or study linked from a post | Name the company or journal. | Cite the original page, not the post about it. |

**Citing: the board's rule.** Close each paragraph with one reference mark listing every source it drew on, for example [2] or [2, 5]. Every section cites at least one source or embeds at least one post.

The demos put marks after individual sentences and wrote several sources as separate marks ([1][2]). The board's rule is the better fit, for four reasons:

- **Cleaner to read:** the demos' many marks made short paragraphs look busy.
- **Already checked by code:** `cite-once-per-paragraph`, `reference-every-claim` and `references-at-the-end` exist, so nothing new needs building.
- **Same style everywhere:** model posts and industry posts cite the same way.
- **The demos' habit was a side effect:** their render code allowed only one source per mark, so it was never a style choice.

The demos are not being changed now; their marks can be updated if they're rebuilt.

---

## 4. Industry profiles

Each industry gets a small profile file that the writer and the checker both read. No label is hard-coded in the render code.

```yaml
# industries/healthcare.yaml  (example)
key: healthcare
name: Healthcare & Life Sciences
landing_title: AI Healthcare & Life Sciences Industry
tagline: Reporting on how AI is changing care, clinics, labs and the business of health, written for the people who work in them.
reader: >-
  Clinicians, practice managers, health IT and operations staff, life-science researchers,
  and informed patients. Not ML engineers. They care about safety, privacy, workload,
  cost and who is accountable.
disclaimer: Nothing here is medical advice.
tool_cta: Choosing AI for your clinic or lab?
vocabulary:              # the industry's own words; the writer uses these for people, places and work
  people: [clinician, doctor, nurse, pharmacist, patient, practice manager, researcher]
  places: [clinic, practice, hospital, ward, lab, pharmacy]
  work: [visit, consultation, note, record, referral, prescription, claim, trial]
sensitive: true          # adds the disclaimer and the "no treatment advice" check
themes:                  # seeds for story spotting; the data decides which are live
  - lab results and records
  - billing, coding and denials
  - scribes and clinical notes
  - drug discovery and protein design
  - diagnosis claims and benchmarks
  - medical models
  - clinical trials
  - front desk, booking and intake
  - medication safety
  - hospital operations and robots
```

**What exists today (manual).** The profile is three entries per industry in the builder's shared module (`kite_parts.py`, kept in a session scratchpad on one machine and **not versioned or in this repo yet**, as of 2026-12-08): a display label, an advice line ("Nothing here is legal advice.") and the job named in the tool box ("legal work"). A new industry is added to all three before its first story. Moving these into `industries/<key>.yaml` is the agent's first build step.

**The readers so far:**

| Industry | Reader | Their "so what" |
|---|---|---|
| Retail & E-commerce | Store owners, marketplace sellers, e-commerce and support teams | Sales, trust, returns, workload, being found by AI assistants |
| Healthcare & Life Sciences | Clinicians, practice managers, health IT, researchers, patients | Safety, privacy, accountability, workload, cost of care |
| Finance & Banking | Finance teams, advisers, risk and compliance staff, informed consumers | Accuracy, audit trail, regulation, fraud, cost |
| Marketing, Content & SEO | Marketers, content and social teams, SEO specialists | Voice, reach, being cited by AI search, workload |
| Hospitality, Travel & Food | Restaurant and hotel owners and staff, travellers | Bookings, pricing, guest trust, allergens and safety |
| Data & Analytics | Analysts, data engineers, BI teams | Correct numbers, definitions, trust in automated answers |
| Legal & Compliance | Lawyers, small firms, in-house counsel, legal technologists | Accuracy of authorities, confidentiality, liability, billing |
| Education & Research | Teachers, students, researchers, editors and reviewers | Learning, fair assessment, research integrity |

**Use the industry's own words, not a banned list.** With more than 20 industries, a list of words to avoid would never end. Instead, each profile lists the words its readers use for people, places and work. The writer is told to use those words, and the template supplies no wording of its own:

- Every label, box and button on a story page comes from the profile, or from the draft's own `labels`.
- The render code holds no reader-facing default text. A missing label stops the build instead of falling back to a default.
- The editor still reads each draft for wording that belongs to another industry.

---

## 5. Formats, templates, headlines and hooks

### 5.1 The evidence decides the format

| What the kept posts mostly are | Format | Shape |
|---|---|---|
| How-to posts, specs, build checklists | **Tutorial** (numbered steps) or **Field guide** (sections by situation) | "Step 1: ...", or "Know the form, not just the name" |
| People describing real use at work | **Field report** | Scenes from the field, then what they teach |
| Studies, launches, news | **Research radar** (several items) or **Analysis** (one development) | Signals, then what to watch |
| Strong views on both sides | **Debate** | Case for, case against, where we land |
| Popular claims plus counter-evidence | **Myth vs reality** | "Claim 1: ..." with **Myth.** / **Reality:** |
| New tools and launches | **Roundup** | One short section per tool, with a common test |
| A concept readers keep asking about | **Explainer** | What it is, how it works, where it breaks, who decides |

**Every format, every week.** Each week the agent tries every format for every industry. It leaves a format out only when that week's eligible posts can't support it. The counts below are a quick **floor** that rules a theme out early; whether a story is written is decided by its **required roles** (§6.3). Both are unmeasured starting values, to be tuned on the first runs:

| Format | Minimum evidence for the week |
|---|---|
| Tutorial | 1 detailed how-to or spec source (a long GitHub issue or a dev.to walkthrough) plus 3 more on the same task |
| Field guide | 2 how-to sources plus 2 sources on risks or failures, on one theme |
| Field report | 3 posts from people describing real use at work, from at least 2 platforms |
| Research radar | 4 study, launch or news items on one theme |
| Analysis | 1 main development plus 3 sources that add facts or reactions |
| Debate | 2 sources on each side of one question |
| Myth vs reality | 3 posts stating a popular claim plus at least 2 sources that test it |
| Roundup | 4 tool or launch posts in the industry |
| Explainer | 1 concept that 3 or more posts ask about or explain, plus 1 detailed source |

Every format also needs the general rules in §6.3: 5 to 10 sources, at least 2 platforms, and no source reused in another story on the industry's landing page.

**Rules:**

- Within one week, a source is used in one story only. When two formats compete for the same posts, the format with fewer other options takes them first.
- No two neighbouring cards on the landing page share a format.
- A **Debate** or **Myth vs reality** story needs opposing views among its sources, or it is not written that week.
- Industry stories are **about 700-1,100 words** (a 5-6 minute read), with 4-6 sections. This replaced the earlier 1,400-1,900 words (decision 1, revised 2026-12-04): the longer drafts were where filler and repetition crept in.
- **Formats used so far:** Field report, Field guide, Tutorial, Explainer, Analysis, Debate, Myth vs reality, Research radar and Essay (one, Retail). Roundup is defined but unused.

### 5.2 The template every story fills

As stored today (`judge/industry_blogs.py` `FIELDS`; `validate()` refuses a missing or mistyped field):

```
domain, slug, position, kind     the industry, a unique slug, order on the landing page, the format
style, mark                      one of six header styles; `mark` is the watermark word or marker phrase
hook                             one line above the title: who it is for and why now
title                            the headline (WRITING.md "Headlines")
accent                           the second, coloured line: turns the title, never restates it
dek                              1-2 sentences: what is in the story and its strongest evidence
read_minutes, written_on         estimated reading time; the date written
cover {svg, alt}                 a Kite-style SVG scene and its alt text (§10)
toc                              the sections' ids and short labels
body_html                        lede, sections, embed slots, figure(s), the tool box, an optional
                                 checklist, the numbered references and the "how this was made" note
embeds [{platform, url, caption}]  X and Reddit posts, captioned in our words
references                       how many numbered references the body lists (checked against it)
related [slugs]                  "keep reading", same industry
```

The demo template's takeaways, FAQ and per-story labels were dropped in the 2026-12-02/04 rewrite: they repeated the body and made every story the same shape. A checklist is used where the format calls for one (tutorials, field guides), not by default.

### 5.3 Headlines

**WRITING.md "Headlines" is the rulebook** (merged on 2026-12-04 from the team's headline brief and the rules learned writing these stories). The agent's job, in order:

1. **Before drafting:** record the story's central insight, its intended reader, that reader's search intent and the primary search term.
2. **Draft twelve titles** from different approaches: curiosity, problem, contrarian (only when the evidence supports it), benefit, data, question, comparison, insight, experience (only from a documented, sourced case) and future (only from a development that has happened). Never twelve variations of one. No curiosity device on a research radar or straight news item.
3. **Hold each against the quality bar**, which exists to make sure the chosen title is the best one, not to score it: curiosity 20, relevance to the reader 20, specificity 15, accuracy 20, natural phrasing 15, findable in search 10. A title well short of 80 of 100 is not good enough yet, and **accuracy is never traded**. No figure reaches a page or a payload (CLAUDE.md rule 3).
4. **Shortlist three**; name the best overall, best for search and best for curiosity; use the overall winner as the title and put the search phrasing in the accent or dek when they differ. All twelve options and a line on why the winner won go in the selection log.

**Rules the agent must meet (code-checked where marked):**

- At most one number in the title, and only the most telling fact. *(code)*
- Every number in a headline appears in the body with its source. *(code, once source text is stored)*
- The title makes sense on its own, in a search result or a shared link.
- The hook pays off in the first paragraph; the hook never repeats the title.
- The accent turns the title; it never restates it, and no accent wording repeats within an industry.
- No two titles in one industry share a shape or an approach. *(code: shape)*
- None of the generic structures ("Everything you need to know", "The ultimate guide to", "10 amazing ways", "X explained: a comprehensive guide", "The future of X") and none of the hype words (mind-blowing, shocking, insane, revolutionary, unbelievable, must-read, game-changing, secret revealed). *(code)*
- Questions are allowed where the reader is already asking them (debates, explainers); the earlier "never a question" rule is withdrawn.

**Titles that worked** (each from a different approach):

| Approach | Title |
|---|---|
| Scene | "The lawyer kept typing. The judge wanted his own answer." |
| Insight | "Peer review wasn't built for papers nobody checked." |
| Data | "Every student scored 100%. That was the problem." |
| Question | "Your supervisor uses AI. Are you allowed to?" |
| Benefit | "How to plan lessons with AI and keep the teaching yours" |
| Problem | "Your Black Friday discount may look like a red flag to AI" |
| Myth named | "“AI solved it” is where the checking starts." |
| Comparison | "What a small law firm can hand to AI, and what it can't" |

### 5.4 Hooks, deks and ledes

- **Hook (above the title):** the stake in one line. "Medication errors hide in the gaps between records." "The front desk is where most clinics will meet AI first."
- **Dek:** what the story covers, then the format in two words. "... What AI can do for each, and the checks that keep it safe."
- **Lede:** open in the reader's world, not on the technology. Name what changed this season and what the story will do. It answers the reader's question in the first paragraph (`lede-answers`).
- **Section headings:** specific and descriptive, so that read as a contents list they tell the story; questions allowed in an explainer; never one already used on the board, and two stories of the same format never share a heading set. A tutorial may number them ("Step 3: Verify, read back, then confirm"). A myth story may use "Claim 2: ...".
- **Checklist titles:** where a story has a checklist, its kicker and title are worded for the industry and the story ("Before AI touches your next lesson" / "The lesson-planning check").

---

## 6. Choosing stories and sources

**The principles** (2026-12-07). Code chooses the posts and a person approves the story; the model only writes (rule 2). Only structural tests may rule a post out from day one; every quality signal is a weight that ranks posts and becomes a filter only after its error rate is measured on a hand-labelled sample (rule 8). Every count in a run report carries its population, "8 used of 677 candidates in this topic" (rule 7). Validation scores order candidates and are recorded in the selection log; none reaches a page (rule 3). Every threshold below lives in a versioned contract file with no default in code (rules 5 and 12), and every value is a starting value until measured.

### 6.1 Which posts are eligible

**The pool** (as used by hand since 2026-12-03): the industry's kept, non-duplicate posts with enough text, inside the harvest window, while their text has not been cleared, **plus posts cross-tagged to it** (flag `also_matches:<industry>`, marked cross-tagged in the selection log).

```sql
-- own posts
verdict = 'kept' AND domains @> ARRAY[:industry] AND canonical_of IS NULL
-- cross-tagged posts
UNION
verdict = 'kept' AND flags @> ARRAY['also_matches:' || :industry]
     AND NOT domains @> ARRAY[:industry] AND canonical_of IS NULL
```

- Query with `domains @> '{x}'` (it uses the GIN index; `= ANY()` hung on the shared DB).
- **Flags lower a post's priority; they never exclude it** (CLAUDE.md rule 8): `heavy_poster`, `ai_far_from_industry`, `low_engagement`, `domain_from_terms:<x>`. The selection log notes when a used post carried one.
- **Platforms:** X and Reddit as embeds; GitHub, Hacker News, dev.to and **Bluesky** as numbered references; **Instagram is not used** (mostly images with short captions).
- Read the shared DB with a read-only session (`default_transaction_read_only=on`). The agent never writes to `iai_item`. The connection sometimes drops mid-query; retry.

### 6.1.1 Validating each post: the baseline

Every candidate gets a **validation record**: its gate results, its signal values and a one-line reason. That record is its row in the selection log (§6.2, step 7). The fields come from `iai_item`: `title`, `body`, `created_at`, `platform`, `author_id`, `engagement`, `flags`, `domains`, `content_type`, `stage_guess`, `matched_terms`, `ai_terms`, `canonical_of`, `share_count`, `text_cleared_at`.

**Gates: structural only, safe from day one.**

| Gate | Rule | Why it can be a filter now |
|---|---|---|
| Kept and current | `verdict = 'kept'`, no `canonical_of` | already decided upstream |
| Text present | `text_cleared_at` unset; not a placeholder (`[removed]`, `[deleted]`) | there is nothing to verify against otherwise |
| Long enough | body at least the minimum (start: 250 characters) | below it there is nothing to report |
| Platform allowed | X and Reddit only as embeds; GitHub, Hacker News, dev.to and Bluesky as references; Instagram excluded | publication rules |
| Inside the window | posted inside the story window (start: 60 days, plus one older anchor) | freshness |

**Signals: weights that rank, never exclude until measured.**

| Signal | How code measures it | Weight |
|---|---|---|
| **Relevance** | distinct theme terms in the body (not the title alone); an AI term within `ai_near_industry_words` of an industry term; theme terms in the first 100 words; no `ai_far_from_industry` | highest |
| **Substance** | a specifics detector: numbers with units or context, numbered steps, code, named tools or models (matched against the board's aliases), a link to a primary page; `thin` when the body is only a title and a teaser | highest |
| **First-hand** | patterns ("we deployed", "I tried ... and", "in production", "our team", a figure tied to "our"); `stage_guess` | high |
| **Originality** | first in its duplicate group; not a quote of another post, a bare link or an aggregator repost; `share_count` | high |
| **Author track record** | from the board's own history for this `author_id`: share of past posts kept, first-hand and promotional, and share used in approved stories; `heavy_poster`. **Not followers or verification badges**: reach is not reliability | medium, growing with history |
| **Relative engagement** | against the platform's and the author's usual post; saves and replies count more than likes; many replies on a small post marks a debate | tiebreaker |
| **Keyword richness** | the number of **distinct** theme terms, capped, feeds relevance only. Density is never a signal; list-shaped, link-heavy text gets a `listicle` flag | relevance only |
| **Freshness** | decays with age; evergreen formats tolerate an older anchor | low |
| **Risk flags** | promotion, affiliate, hiring, `support_chatter`, `market_chatter`, `for_sale`, `reply_fragment`, satire markers, personal accusations, medical or legal advice | lower the rank; a used one is labelled in the story |

**Why keyword richness is not quality:** the most keyword-rich posts in every pool written by hand were "50 websites ..." lists, prompt packs and hiring ads.

**The ranking order inside a role:** relevance, then substance, then first-hand, then originality, then author track record, then relative engagement, then freshness. The record keeps each comparison, so the log shows why one post beat another.

### 6.2 Spotting a story

Each week, per industry (the outline; how themes are formed, qualified, ranked and matched to formats is set out in §6.5, which governs where the two differ):

0. **Assign every pool post** to a topic or to "unassigned" (by hand today: a regex per topic, `<industry>_cover.py`), and report pool size, assigned and unassigned counts. Read the unassigned bin's most-engaged posts for themes the topics missed, and sample a noisy X-heavy topic before counting it as a story.
1. Group eligible posts from the last 30–60 days by theme, using the profile's theme seeds plus clusters from post text.
2. Pass over a theme when more than half of its sources already appear in a live or pending story (`planner.max_repeat_share`).
3. For each format, find the themes that clear its floor (§5.1) and whose **required roles** can be filled by validated posts (§6.3).
4. Rank those themes by source depth and substance (full first-hand texts, long GitHub issues and primary pages count more), then disagreement (a theme with two sides ranks higher), then freshness, then engagement. Substance comes before freshness, as in §6.3; the earlier order (freshness first) is withdrawn.
5. Give each format its best theme, using each source only once in the week. Formats with fewer candidate themes choose first.
6. A format with no theme left is skipped for the week. The run report names it and says which minimum was not met.
7. **Write a selection log per story**: every candidate in its topic, marked embedded, cited or rejected, with a one-line reason (aggregator repost, promotion, one-line reply, covered by another post, belongs to another story, unverifiable anecdote). Today it is a JSON file in the scratchpad (`selection/<slug>.json`); the agent stores it in the database beside the story and Admin shows it.

### 6.2.1 When a format has more than one good story

One story per format is the default, not a ceiling. A strong second candidate is written, merged or held, and never silently dropped. The numbers below are unmeasured starting values, to be tuned on the first runs.

**1. Score every candidate.** Every theme that meets a format's minimum gets a quality score, not only the best one. The score is built from:

| Signal | Counts more when |
|---|---|
| Source depth | Sources are full texts, long GitHub issues or original company and study pages, not teasers |
| Practitioner voices | Posts come from people doing the work, not makers promoting their own product |
| Balance | Two sides are present where they exist, from more than one platform |
| Freshness | Posts are recent |
| Novelty | The angle is not already covered on the board |
| Engagement | Posts beat their own platform's usual level |

**2. A second story in the same format is written this week** when all of these hold:

- it clears the format's minimum with room to spare: **1.5 times** the minimum;
- its score is at least **80%** of the top candidate's score;
- it covers a different theme and shares **no sources** with the first story.

The cap is **2 stories per format per industry per week**, to keep the editors' load manageable.

**3. Merge rather than split.** When two candidates in one format overlap in theme, they become one stronger story, not two thin ones.

**4. Hold, don't drop.** A good candidate that misses the cut goes into a **held queue**.

- Next week it is re-scored first, with any new posts added.
- It may move to another format that has no story that week, if its evidence meets that format's minimum.
- Held candidates do not lock their sources. Only drafted stories do.
- **Third and later candidates are always held.** However good they are, a format never gets more than 2 stories in a week.
- **Order inside the queue:** held candidates in one format are ranked by score. A tie goes to the one closest to expiry.
- **Held candidates go before new ones.** Next week, a held candidate that still meets the bar (point 2) takes that format's slot before any new candidate, so fresh posts can't keep pushing it back. A new candidate competes only for the slots left over.
- **Second-week alert:** a candidate held for a second week is flagged to an editor in Admin → AI in industries blogs. The editor can promote it, merge it into another story, or let it expire.

**5. Time-sensitive formats go first.** Research radar, Analysis and Roundup lose value quickly, so a qualifying second candidate there is written this week. Tutorial, Field guide, Explainer, Field report, Debate and Myth vs reality are evergreen, and a second candidate there may wait one week in the queue.

**6. Expiry is visible.** A held candidate expires when its sources pass **60 days** old, or when another story covers them. Nothing expires quietly. The weekly run report lists every candidate as written, held, merged or expired, and an editor can rescue any held or expired candidate by hand.

### 6.3 Filling the roles: 5–10 sources per story

Each format has **roles**, and a story is written only when its **required** roles (in bold) can be filled. Each role takes its best validated candidate (§6.1.1 order). A post fills one role, in one story, once per week. The selection log records the role each post filled.

| Format | Roles |
|---|---|
| Field report | **an opening first-hand scene**; **2+ supporting cases** from different settings and platforms; a context figure |
| Field guide | the reader's situation; **one practitioner source per practice**; **a failure or risk** |
| Tutorial | **the anchor procedure** (the most exact steps; a long GitHub issue or detailed post); sources that confirm, extend or warn about steps |
| Explainer | the question readers ask; **the mechanism** (the most detailed source; an older one is fine); **a limit or failure**; who decides |
| Analysis | **the primary source of the development**; 2-3 sources adding facts; **a reaction against** |
| Debate | the framing; **the strongest case for**; **the strongest case against**; evidence that settles part of it. The strongest advocate, not the most popular |
| Myth vs reality | per claim (3-4): **the claim as people state it** (a real, held claim, not a straw man) and **a stronger source that tests it** |
| Research radar | per item (4-6): **its primary source**; a caveat. Preprint or vendor status labelled; no curiosity framing |
| Roundup | per tool (4-6): an independent user before the maker; one common test |
| Essay | 3+ sources grounding one argued view; **one that challenges it** |

**General rules for every story:**

- **Relevant:** about the theme, not a passing mention.
- **Balanced:** a source that cuts the other way where one exists. At most one maker-promo post per product. **Vary the embed count** across an industry (the stories so far carry 5-8; not every story should); a story may be mostly references.
- **Substance over engagement:** engagement breaks ties; it never outranks a first-hand, specific post.
- **Fresh:** mostly from the last 60 days; one older anchor is fine.
- **Original first:** where a post links a company page, study or journal the board holds, cite that, and say so in the pack.
- **Not reused:** no source appears in two stories on the same landing page.
- **Thin sources are labelled:** a teaser-only body is `thin: true`; the writer reports its title and opening, nothing more.

### 6.4 How a theme is decided, two other routes, and the decision log

**How themes were set by hand (the 56 stories, 2026-12-02 to 12-07).** Per industry, in order:

1. **Snapshot the pool.** The industry's kept posts plus cross-tagged ones, read once from the shared database into a file (`<industry>_pool.json`; for example 1,595 posts for Legal, 2,665 for Education & Research).
2. **Survey before naming anything.** Read the most-engaged posts on each platform, and a spread of ordinary ones, and list the subjects that recur.
3. **Write topics as patterns.** Five or six topics per industry, each a set of terms (`<industry>_cover.py`; Legal: courtroom, legal research, contracts, firm operations, patents). Every post is assigned to one or more topics or to "unassigned", and the counts are printed per topic, per platform and for cross-tagged posts.
4. **Read the unassigned bin.** Its most-engaged posts are read for themes the patterns missed. This found the metric-definitions theme in Data & Analytics, the UKRI grant item in Education, and confirmed that Legal's leftovers were noise.
5. **Sample the noisy topics.** An X-heavy topic is read before it counts. Legal's "due diligence" and "copyright" were mostly noise and were dropped.
6. **Read each candidate topic's best posts.** The top 60 or so per topic, with lists, hiring ads and prompt packs filtered out, are read, then the full text of the promising ones.
7. **Pick the themes.** A topic becomes a story when it holds enough first-hand, specific material for some format, does not overlap a story already written, and gives the industry a different format from its other stories. The number of stories per industry followed the material (4 to 12), and the user was told the estimate before writing (for example "about five strong, a possible sixth").
8. **Choose the format from the material:** two real sides became a debate, a repeated claim with evidence against it a myth vs reality, procedures a tutorial or field guide, first-hand scenes a field report, a mechanism readers ask about an explainer.

Steps 7 and 8 were a person's judgement (Claude Code's, then the approver's); nothing scored them. The weaknesses of doing it this way are the pitfalls §6.5 is built around.

**Two routes not yet designed** (to be worked out before the agent runs):

- **A story on one post** (for example a "Close read" of a detailed build write-up, a study or a first-hand failure): one anchor post that tops the substance and first-hand signals, optional context, a limit or counter-view or a plain "none found". It must add context and meaning, never retell the post; a private person is named only as the source names them, and the dek says it is a close read of one post.
- **A topic commissioned by an editor:** a person names the topic (and optionally a format or an anchor post); the agent skips spotting, searches the pool for it, and runs the same gates, signals and roles. When required roles cannot be filled it reports the gap instead of writing a thin story; the editor narrows the format, allows a labelled limited-evidence story, or waits.

**The decision log, once automated.** Every run writes a log beside each story and a run summary, stored in the database and shown in Admin:

- the topics formed and the pool counts behind them (assigned, unassigned, cross-tagged);
- the themes considered per format, which won and why, and the formats skipped with the floor or role they missed;
- how the story started: spotted by the agent, commissioned (by whom), or a single-post story (which anchor);
- the roles filled and unfilled, the post in each role, and every candidate's validation record (gates, signals, decision, reason) - the selection log of §6.2 step 7;
- the twelve title options and why the winner won (§5.3);
- the check results and repair rounds, and finally the approver's decision and any edits.

### 6.5 Setting the theme once automated

Code forms, qualifies, ranks and matches themes; a model may only propose a theme's name; a person approves the week's theme plan until the logic is measured (rules 2, 3 and 8). Every threshold is a starting value in the contract file, and every count shown carries its population (rule 7).

**1. Validated posts only, with coordination collapsed first.** Only posts that passed the gates (§6.1.1). Near-duplicates and posts sharing one link are collapsed **before anything is counted**, so ten accounts pushing one link are one voice. Also loaded: the industry's live and pending stories and their posts, the profile's theme seeds and their synonyms, and any editor commissions.

**2. Form topics from strong anchors first, at two levels.**

- **Anchors:** shared links and named entities (models, products, studies, laws, organisations), matched against the board's aliases and the profile's seed dictionaries. Editors maintain **synonyms** in those dictionaries, so one theme worded two ways is still one theme.
- **Events** (short bursts): posts sharing a link or an entity within a few days. **Themes** (recurring over weeks): posts sharing anchors and distinctive phrases, clustered on term statistics (TF-IDF over phrases plus anchor overlap).
- A **merge pass** joins candidates that share anchors. Short X posts are attached to a cluster by their links and entities rather than clustered on their few words.
- Code only. A semantic-embedding model is a model call needing its own rule-2 decision; it is added only if the measured missed-theme rate (step 10) shows anchor and term clustering missing too much.

**3. Describe each candidate in code:** independent authors (after collapsing); platforms, each as a count and a share of the pool; burst or steady; the content-type mix; the first-hand and specific share; the promotional share (vendor domains, affiliate patterns, the `promo` flags); disagreement and failure terms; sensitive flags (health, legal or financial advice, a private individual at the centre); and five sample posts picked across platforms.

**4. Qualify a candidate as a theme.** Floors **scale with the pool**: a small industry gets lower floors and a longer rolling window, a large one higher floors. All must hold:

| Test | Guards against |
|---|---|
| enough **independent** voices on 2+ platforms, counted after collapsing | campaigns and one prolific account |
| promotional share under a cap | vendor-driven clusters becoming marketing stories |
| enough first-hand or specific posts | trends with thin substance |
| **one meaning:** at least two co-occurring anchors, and ambiguous terms checked against the ambiguous-phrase list | one word gluing two meanings together ("agent" in software and in travel or insurance) |
| **reader relevance:** the theme speaks to the profile reader's work (its vocabulary of people, places and work); a purely technical cluster is routed to an explainer or to the engineering industry, not dropped | engineering themes crowding out what the industry's readers need |
| at least one format's required roles can be filled (§6.3) | a theme no format can carry |

**5. Novelty by development, not by wording.** A theme already covered in a live or pending story returns only when **a new event has joined it** or enough **new first-hand posts** have arrived since that story. Otherwise it **cools down** for a set number of weeks. Text similarity alone neither blocks a real follow-up nor lets a reworded repeat through.

**6. Rank with balances built in** (an unshown order, logged, never on a page):

- reader relevance and substance first, then disagreement, then novelty;
- engagement **normalised per platform**, as a tiebreaker only, so X's volume does not decide;
- a fixed **mix of event and evergreen** themes each week, so news does not crowd out the evergreen formats;
- an **author cap** across stories (one author anchors at most a set number of stories a month), so author track record does not become a popularity loop;
- **exploration slots** for strong posts from authors new to the board.

**7. Match themes to formats, with no quota filling.** An assignment in code: each theme goes to the format whose required roles it fills best (an event to analysis or research radar; two strong sides to a debate; a repeated claim with a test to myth vs reality; procedures to a tutorial or field guide; first-hand scenes to a field report). A format is written only where its roles fill; **fewer, better stories beat a full grid**, so "every format every week" (decision 7) becomes a ceiling, not a target. Commissions take their slot first. An exceptional single post is offered as a single-post candidate (§6.4). A theme qualified in two industries goes to the industry whose readers it serves most; a second industry needs its own angle and its own posts. Qualified themes left without a slot are held (§6.2.1), never dropped.

**8. The theme plan, reviewed with its evidence.** Before any drafting, Admin shows each theme with its counts and their populations, its five sample posts, its sensitive flags, why it qualified, its format, and what was held, cooled down or skipped. An editor approves, vetoes, swaps a format or commissions a theme; **a change needs a one-line reason**. Sensitive themes always need an explicit approval. The override rate is tracked, and the plan may proceed on its own after a set time only once acceptance is measured as high.

**9. Names only from the posts.** A model may propose a theme's name, accepted only if its words occur in the theme's posts. No angle or claim is written at theme stage; the writer develops the angle later, from the verified pack.

**10. Close the loop and measure.** Recurring themes found in the unassigned bin become **suggested keywords for the harvest**, applied only when a person approves them, so a theme the keywords never caught can still be found. Measured every few weeks: the **missed-theme rate** (a person reads the unassigned bin and one or two topics in full), the **repeat rate**, the **override rate**, and the **author concentration** (share of stories per author). All of it goes in the decision log (§6.4).

**The pitfalls and their guards, in one place:**

| Pitfall | Guard |
|---|---|
| One theme worded two ways, or short X posts with few words | anchors first, editor-kept synonyms, a merge pass, X attached by links and entities (step 2) |
| Fixed floors killing niche themes in small industries | floors scaled to the pool, a longer window, the single-post route (steps 4, 7) |
| Coordinated accounts looking independent | collapsing duplicates and shared links before counting (step 1) |
| One word, two meanings | two co-occurring anchors plus the ambiguous-phrase list (step 4) |
| Novelty that blocks follow-ups or passes rewordings | novelty by new development, with a cool-down (step 5) |
| Engineering themes over the reader's needs | the reader-relevance test and routing (step 4) |
| X's volume shaping the themes | platform-normalised engagement; platform shares shown (steps 3, 6) |
| News crowding out evergreen stories | a fixed event and evergreen mix (step 6) |
| Weak themes filling empty format slots | no quota filling (step 7) |
| A popularity loop around familiar authors | an author cap and exploration slots (step 6) |
| Themes the harvest keywords never caught | unassigned review feeding suggested keywords, approved by a person (step 10) |
| A plan approved without reading it | evidence in the plan, a reason for every change, the override rate tracked (step 8) |
| A model slipping a claim into a theme's angle | names only, checked against the posts; no angle at theme stage (step 9) |
| The same theme in two industries | assigned to the industry whose readers it serves; a second needs its own angle and posts (step 7) |
| Sensitive themes treated like any other | sensitive flags, always an explicit approval (steps 3, 8) |

---

## 7. The research pack (the writer's only input)

The writer sees this pack and nothing else: no web, no DB and no other stories. Code builds it.

### 7.1 Verifying the chosen posts before writing

Writing by hand, this was "read every post in full". For the agent it is code, plus model proposals that code checks:

1. **Full text only.** A source's whole stored text goes in; a truncated or cleared text makes the post unusable. *(Flaw: a 1,900-character excerpt cap hid a satire's punchline and a trading context.)*
2. **Thin marking.** A title-and-teaser body is `thin`; only its opening may be reported.
3. **Facts and figures with locations.** Every number, date and named entity the writer may use is extracted with its exact span; a figure not found in the text is dropped.
4. **Attribution split.** Quoted text (inside quotation marks, after "says" or "according to") is separated from the poster's own comment and checked against the text: "the poster quotes Gelbart: ...; the poster adds: ...". *(Flaw: the Gelbart misattribution.)*
5. **Pronouns.** Set only when the source states one; otherwise empty. *(Flaw: guessed pronouns in 3 of 8 industries.)*
6. **Source kind.** Vendor or self-promotion, self-reported result, preprint, one person's estimate, satire; the writer must label it in the text.
7. **Exact engagement.** Reply and view counts as stored. *(Flaws: "a busy thread" was 14 replies; "dozens" was 33.)*
8. **The primary page.** Where a post links a study, repo or company page the board holds, that page is cited and the post is described as reporting it. *(Flaw: hype summaries used where the abstract existed.)*
9. **Embed status.** X and Reddit posts are packed as embeds, their text marked "for checking, never to quote".

The pack therefore also carries, per source: `quotes` (the attribution split), `source_kind`, `engagement` and `primary_of`.

```json
{
  "industry": "healthcare",
  "profile": { "...": "industries/healthcare.yaml, as above" },
  "story": {
    "theme": "AI scribes and clinical notes",
    "format": "Field report",
    "angle": "Scribes reached national scale; careful clinics start with data rules",
    "style": "marker",
    "landing_titles_in_use": ["Six years of lab results went into a chatbot.", "..."],
    "headings_in_use": ["..."],
    "heading_sets_by_format": {"Debate": ["..."]},
    "endings_in_use": ["what to watch", "verdict", "..."]
  },
  "sources": [
    {
      "id": "s1",
      "kind": "reference",                       // or "embed"
      "platform": "GitHub",
      "url": "https://github.com/.../issues/16",
      "title": "[P1-14] Start the DPIA and processor due diligence ...",
      "author": null,
      "date": "2026-10-20",
      "thin": false,
      "text": "full stored body, cleaned",
      "facts": ["plans a DPIA before any real patient audio", "asks where data is stored", "..."],
      "figures": ["10,000"],                     // every number the writer may use from this source
      "pronoun": null,                           // set only when the source states one
      "is_promo": false,
      "view": "supportive | critical | neutral | satire"
    }
  ],
  "team_notes": []                               // our own tests; the only basis for "we tried"
}
```

`facts` and `figures` are extracted by code where it can, and by a cheap model pass checked against the text. A figure the checker cannot find in `text` is dropped from the pack.

**`text` is the full stored body, never an excerpt** (lesson in §2). The pack's sources and their text are **stored with the story** when it is ingested, so the code checks in §8 can run against them later and the approver can see what the writer saw. Until that storage exists, the checks run from scratch scripts against the shared DB at writing time.

---

## 8. The pipeline

```
 1 Pool        industry's kept posts + cross-tagged posts (§6.1)               code
 2 Validate    gates and signals per post; validation record (§6.1.1)         code
 3 Cluster     every post into a topic or "unassigned"; coverage report        code
 4 Spot        themes per format: floor met, required roles fillable (§6.2)    code
 5 Select      fill each role with its best validated post (§6.3)             code
 6 Verify      full text, facts, figures, attributions, kinds (§7.1)          code (+ model proposals, code-checked)
 7 Pack        research pack: only what was verified (§7)                     code
 8 Headlines   central insight, reader, search term; twelve titles (§5.3)    model proposes
 9 Write       draft from the pack, every sentence mapped to its sources     model (§9)
10 Check       story checks (below); failures go back with exact lines       code
11 Repair      up to 3 rounds; still failing → parked with its report        model + code
12 Draw        Kite cover and figure from the kit of parts (§10)             code
13 Store       `ingest` → industry_blog_post, `pending`, with pack, selection
               log and check report (validate() refuses; never overwrites)   code
14 Review      Admin → AI in industries blogs: approve / reject / move back  person (§12)
15 Publish     approved only; the page cache forgotten on a decision          code
16 Learn       selection logs and editor edits tune the weights (§13)        code + person
17 Watch       dead embeds, deleted posts, corrections → back to review      code
```

**Where a story lives:** in the shared database only. Story files are not committed to the public repo (decided 2026-12-04): a draft would be public before anyone approved it, and the repo and DB copies drift. The 29 Finance, Healthcare and Retail files that were in the repo were removed on 2026-12-08 (each is in `industry_blog_post` with an identical doc); they remain in the repo's history, which #713 settled leaving as it is. No story file is added; a test fails if one is. Drafts while writing by hand sit in the session scratchpad.

**Corrections to an approved story** are written into its row in place, keeping its state and approver (`sync_docs.py` today), and the change is announced to the team.

### The code checks (step 10)

The writer returns a **map from each sentence to the source ids it relies on**; sentences with none are marked as context or opinion ("we") and counted. A draft is refused if any check fails, except where marked as a warning.

| Check | Refuses | The flaw it closes |
|---|---|---|
| **Structure** | a missing field, markup outside the allowlist, an embed not in a slot, a reference count that does not match, a malformed cover (`validate`, at ingest; **running today**) | broken pages |
| **Copying** | more than 5 consecutive words shared with any source, captions, title and dek included (`runs2.py` today) | 6-11 word runs, mostly in captions |
| **Numbers** | a number not in a mapped source | invented or rounded figures |
| **Platform rule** | a sentence relying on an X or Reddit source whose post is not embedded | claims from unembedded posts (Athena, 263/653, Lucciola) |
| **Invented reactions** | a reply/reaction lexicon: "the thread", "commenters", "replies said", "sceptics asked" | "Nobody in the thread had a settled answer" |
| **Vague reach** | "widely shared", "many", "dozens", "everyone"; a stated count that does not match the pack | "a busy thread", "dozens" |
| **Scope** | generalisers ("most", "all", "every", "now the heaviest") unless the mapped source says so | "for most small practices", "the caveat everyone shares" |
| **Pronouns** | a gendered pronoun for a person whose pack entry sets none | guessed pronouns |
| **Attribution** | a quoted person's claim mapped to the poster's own comment | the Gelbart blur |
| **Source kind** | a vendor, self-reported, preprint or estimate source used without its label nearby | weak sources read as fact |
| **Promo balance** | more than one maker-promo post per product; a promo post not labelled as the maker's own description | launch campaigns crowding out users |
| **Alignment** | a separate judge model, proposing only: each embed against the sentence before it, its caption and the sentence after; "supported" or "overstated" with a reason. By hand until it exists | "a hospital" for a family practice |
| **Context sentences** *(warning)* | none; sentences from general knowledge (e.g. "Akerlof's market for lemons") are listed for the approver | knowledge from outside the pack, unverified |
| **Headline** | more than one number; a hype word or generic structure; a shape or approach already used in the industry; a title that does not stand alone; a hook repeating the title; an accent restating the title instead of turning it | shared shapes, "Six bots, zero staff, one viral shop", hooks that repeated titles |
| **Set variety** | a second "what to watch" ending in an industry; a heading set reused within a format; the same embed count every time | the four machine-made habits |
| **Length** | outside about 700-1,100 words | length creep |
| **No template text** | a label or box still holding a template default | retail wording in healthcare |
| **Sensitive fields** | in a `sensitive` profile, a missing advice line, or a recommended treatment, dose, product or investment | |
| **AI phrasing and rhythm** *(warning)* | none; tics, AI vocabulary and sentence-length spread are reported (`slop.py` today) | tics, uniform sentences |
| **Render** | a page with console errors; a cover or figure that does not fit (`page2.py`, `shot.py` today) | overflowing labels |

### Flaws from the hand-written stories, and how the agent avoids each

| Flaw seen (2026-12-02 to 12-07) | Root cause | Fix in the agent |
|---|---|---|
| Most X posts never read; good themes found only in "unassigned" | keyword samples, limited attention | cluster the **whole** pool; a coverage report per run; the unassigned bin reviewed |
| Choices hard to audit afterwards | judgement inside a conversation | a validation record and selection log per post, stored with the story |
| Misreading from truncated dumps | output caps while reading | full text only; a truncated source is unusable |
| Inventions (reactions, settings, "a frontier model") | fluent filling-in | the sentence-to-source map plus the reaction, reach and scope checks |
| The same model writes and checks | self-review blind spot | code checks; a **separate** judge model for alignment; a person approves |
| Repeated shapes across stories | one writer's habits | set-level checks against the industry's live stories |
| A fix landing in some copies and not others (repo, scratchpad, database) | several copies of a story | one stored copy in the database, with its pack and checks |
| A local or offline copy taken for the real one | the shared DB down; local mirrors | the agent writes only to the shared DB, as pending; local copies are throwaway and never synced back |
| Approvals with no written reason | approving in bulk | Admin records who approved; an edit is re-checked by code |
| An unrecorded model caller | writing by hand under the #705 entry | the agent's own CLAUDE.md rule 2 entry, `spend_ledger` rows and a per-run ceiling before its first run |

---

## 9. Writer agent prompt

**Which model.** Today the writer is Claude Code, run by hand, spending nothing on the board's key. Automated, the writer is one of the models tracked on the Model Information Board, chosen in Admin from the board's catalogue. It is a new language-model caller, so it needs its own entry under CLAUDE.md rule 2, agreed in review (the AI in industries blogs entry from #705 covers only the hand-written stories), `spend_ledger` rows and a per-run ceiling. Any other board model can be configured the same way. The choice should follow the board's own evidence: pick a model whose reported strengths include long-form writing and instruction-following, at a cost that fits about 6 drafts and 3 repairs a week per industry. Every call is recorded in the spend ledger under the blog stage, and no paid run starts without a go-ahead.

**System prompt**

```text
You are the industry desk writer for the Model Information Board. You write reported stories
about how AI is used in one industry, for the people who work in it.

POINT OF VIEW
- You are a trade journalist with a researcher's discipline. Report first, then judge.
- Report what practitioners, companies, projects, studies and critics said or did, in your own
  words, as you would tell a colleague. Then, separately and marked "we", say what we make of it
  and why. A reader must always be able to tell reporting from opinion.
- Be fair. Where the pack holds more than one view, show both. Disagree with claims, never mock
  people. Never say what a company intended; say what it did.
- Be useful. The reader should finish with something to do this week.

YOUR ONLY SOURCE IS THE RESEARCH PACK
- Use nothing that is not in the pack: no outside knowledge, no remembered facts, no invented
  examples, names, numbers or quotes.
- A source marked "thin" holds only a title and an opening. Report only what that text says.
- Use a number only if it appears in that source's "figures". Write figures as digits. Do not
  compute new numbers, ratios or "doubled".
- First-person experience ("we tested") is allowed only to retell a team note in the pack.
- Use a pronoun for a person only when the source states it. Otherwise use their role or "they".
- If a source is marked is_promo, say it is the maker's own description.

HOW SOURCES APPEAR
- X and Reddit posts (kind "embed") are never quoted and never listed as references. Embed each
  one as {"embed": "<url>", "caption": "<one sentence in your words>"} and credit the platform in
  the text: "An X post described ...", "A family doctor on Reddit ...". A claim from an X or
  Reddit post is allowed only if that post is embedded.
- Never describe the replies to a post. Only the post itself is in the pack.
- When a post quotes someone and adds its own view, keep the two apart.
- The sentences around an embed must say no more than the post itself says. Match its scope
  exactly: the same setting, the same claim, the same strength.
- Other sources (kind "reference") are numbered in order of first citation. Close each paragraph
  that reports something with ONE mark listing every source it drew on, like [2] or [2, 5].
  Every section cites at least one source or holds an embed.
- No handles, subreddits, links or "according to the sources / the posts / the pack" in the text.

LANGUAGE
- Short sentences: average 12 to 14 words, never more than 25. One idea per sentence. Put at
  least one sentence of 8 words or fewer in most paragraphs.
- Paragraphs of 2 to 4 sentences, never more than 6.
- Plain words. Explain each industry term in a short clause the first time it appears.
- Active voice: name who did what.
- No copying: never share more than 5 words in a row with any source, captions included.
- Length: about 700 to 1,100 words. Vary sentence and paragraph length. Vary the ending.
- Exact reach only: state a reply count exactly from the pack or not at all; never "widely
  shared", "many", "dozens". Scope every generalisation to the sources.
- Caps per story: "whether", "rather", "while" at most 2 each; "however" at most 1.
  Never use: ultimately, notably, crucially, moreover, delve, unlock, game-changer,
  revolutionise, "it is worth noting", "when it comes to".
- Never count people or posts ("many users", "dozens of posts"). Name who reported instead.
- British spelling.
- Use this industry's own words for people, places and work: {vocabulary}. Write for this
  reader only; never borrow terms from another industry.
{if sensitive}- This is a sensitive field. Never recommend a treatment, dose, product or investment.
  Readers act with a professional. The page adds: "{disclaimer}"{/if}

HEADLINE AND OPENING
- Follow the industry desk's headline rules. First write down the story's central insight,
  its reader, the reader's search intent and the primary search term.
- Draft twelve titles from different approaches (curiosity, problem, contrarian, benefit,
  data, question, comparison, insight, experience, future), never twelve variations of one.
  Weigh each for curiosity, relevance, specificity, accuracy, natural phrasing and search.
  Accuracy is never traded. Return all twelve in "title_options", then choose the best.
- title: at most one number; makes sense on its own; no shape or approach already used in
  {landing_titles_in_use}; no generic structure ("Everything you need to know", "The ultimate
  guide", "The future of") and no hype word (mind-blowing, shocking, insane, revolutionary,
  unbelievable, must-read, game-changing, secret revealed).
- accent: the second line; it turns the title (the catch, the answer, the stakes or the
  format) and never restates it.
- hook: one line above the title: who the story is for and why now. Never repeat the title.
- dek: 1 or 2 sentences on what is in the story and its strongest evidence, without the
  title's words.
- lede: open in the reader's world with the strongest documented scene or fact; the title's
  promise pays off here.

FORMAT: {format}
{format_shape}
- 4 to 6 sections. Each heading is specific and descriptive, not one of {headings_in_use},
  and not the heading set of another story in the same format.
- One figure: either {"flow": [[emoji, label, note] x 4-5], "line": ..., "caption": ...}
  or {"compare": [[left_title, [4 items]], [right_title, [4 items]]], "verdict": ..., "caption": ...}.
- checklist (tutorials and field guides only): 4 to 8 imperative lines, with a kicker and a
  title worded for this reader and story.
- cover_brief: one paragraph describing a scene for the cover composer (§10): the objects, the
  action and the mood. No text except up to 3 short labels of at most 3 words.

OUTPUT
Return one JSON object with exactly these keys:
title_options [12 {title, approach, why}], hook, title, accent, dek, lede,
sections [{heading, items: [paragraph | embed]}], figure, checklist?, cover_brief,
references [{n, source_id}], sentence_sources [{sentence, source_ids | "context" | "we"}],
we_statements [the sentences that carry our opinion].
No markdown, no commentary outside the JSON.
```

**User message (per story)**

```text
Write the {format} story for the {industry_name} desk.
Angle: {angle}
Reader: {reader}
Header style: {style}{mark}
Research pack:
{pack_json}
```

**Repair message (after a failed check)**

```text
Your draft failed these checks. Fix exactly these lines, change nothing else, and return the
whole JSON again.
{for each failure: check id — the offending text — what the rule needs}
```

---

## 10. Covers and figures

**Today: drawn by code, no image model.** Every story has a Kite-style cover: a flat SVG scene (people, a robot, the story's objects, at most 3 short labels) composed from a shared kit of parts (`kite_parts.py`, not in this repo yet (§4): box, person, robot, chip, tick, cross, spark and so on), and one figure drawn as a dark Kite panel: a flow (4-5 steps), a two-column compare, a table or stat tiles. Each is rendered and looked at before the story is stored (§8, check 4): text fits its frame, nothing overlaps, colours carry meaning the right way round (the "don't" column is the red one).

**Why not an image model.** The covers need exact, legible labels, a consistent house style across 56 stories, and no real person, brand or misleading document; code gives all three at no cost. Generated pictures were tried for the News reports and switched off (CLAUDE.md, "Our reports"). An image model stays an option only for a later decision with its own spend line.

**For the agent:** the writer returns a `cover_brief` and a `figure` JSON; code composes the cover from the kit by scene templates (desk, classroom, courtroom, store, chalkboard...) and draws the figure. An editor looks at every cover before approval.

**Style rules (all industries):**

- Flat illustration on a soft two-tone ground with one large blob; ink outlines; one accent colour per story; different grounds for neighbouring cards.
- **Scene, not symbol:** real objects doing the story's action (a stamp over a page marked "Verified?", a homework screen of 100% rows, a traffic light beside a thesis).
- At most 3 short labels of 1-3 words. No numbers unless the story's own.
- People are simple, faceless figures with varied skin tones. Never a real person or a recognisable face.
- No logos, brand marks, product screenshots, company names or trade dress.
- In sensitive fields: no gore, no needles in skin, no identifiable patient data, no fake records that could pass as real.

---

## 11. Assembly and the landing page

- **Story page:**
  - Header in the chosen style, then the hook, title, accent line and dek.
  - Cover, lede, then the sections, with the figure and the tool box placed where they fit the story (not at fixed positions), worded from the profile.
  - Embeds as cards that load the platform's own embed automatically.
  - Checklist where the format has one, then the numbered references and the "how this post was made" note.
  - "Keep reading" links to the 3 nearest stories, ranked by shared theme and then by format contrast.
- **Landing page ("AI {Industry} Industry"):**
  - Masthead with an edition date and story count, and tabs for each format present.
  - Lead story, a row of three top stories, one "big question" or debate band, then a "more from the desk" grid.
  - Cards show the format, hook, title and accent, dek, "Industry Desk" and the reading time. **No source count**: "From N posts" was removed on 2026-12-04, because it described how a story was assembled rather than anything a reader could use. The count lives on the signed-in Blogs tab (§12).
  - A "How these stories are made" note on the landing page.
  - A yellow preview bar on Admin's preview of a pending story.
- **Order:** the lead is the freshest story with the deepest sources. The band goes to the Debate or Myth vs reality story if one exists. No two neighbouring cards share a format.

---

## 12. Human review and the signed-in Blogs tab

**Admin → AI in industries blogs** lists every stored story with its state. A reviewer previews it (pending stories show a preview bar), then **approves**, **rejects** or **moves it back** to waiting; who decided is required, and moving back keeps the earlier decision in the note. A decision forgets the public pages' cache, so an approval shows on the next load.

The reviewer checks:

1. Every company or product claim against its source link, and every number against its source.
2. Each embed opens and still says what its caption and the sentences around it say.
3. The headline and hook are fair to the evidence, not just catchy; the twelve title options are there to swap in another.
4. In sensitive fields, there is no advice and the advice line is present.
5. The cover shows no real person, no brand and no misleading document.
6. Our opinion lines ("we") are reasonable and clearly separate from the reporting.
7. The selection log: what was used, what was left out and why.

**The signed-in Blogs tab** (`/ai-in-industries?tab=blogs`, `GET /industry-ai/blogs`, built 2026-12-04, local branch `feat/industry-blogs-standard-and-stats`) shows, counts only:

- **By industry:** stories written, published, waiting and rejected; formats used; posts used (embedded and cited, counted once per industry, from stories not rejected) beside the posts the industry kept, not as a share of them; latest written and last approved dates; industries with no story yet, most posts kept first.
- **Posts by story** (`&blogs=posts&industry=<key>`): each story with the posts it used: platform, link to the original, embedded or cited, and the other stories in the industry that use the same post. A post is named by the story's caption or the source's title, never by its text; links to X and Reddit are on this signed-in page only.

The agent's run report (§13) links here; the selection log, once stored in the database, joins it.

**The Info view** has a separate **Writing blogs** part (`/ai-in-industries?view=info&about=blogs`, its own tab beside "Collecting posts" since 2026-12-07; the Blogs tab links to it), laid out to be read: at-a-glance cards, the four steps as cards, link cards, then the rules. It covers how a story is made (choose, write, store, approve), that a language model drafts each story unlike the code-only collecting, where to see the stories, and **WRITING.md itself, read live** from the repo by section (`GET /industry-ai/blogs/writing`): the voice and shape per format, the story template, headlines, language rules, choosing posts, the final read and the **brief for the writer**. Because the page reads the file, a change to WRITING.md shows there without a code change; this plan does not need to repeat the rules.

---

## 13. Cadence and measures

- **Rhythm:** one story per format per industry each week, with a second where §6.2.1 allows it. That makes up to 18 per industry, and usually 9 or fewer. A format is skipped only when the data falls short. Each story is drafted automatically and approved by a person.
- **Weekly run report, per industry:**
  - the stories written, by format;
  - the formats skipped, with the minimum each one missed;
  - the candidates **held**, with their score and the week they expire;
  - the candidates **merged**, and into which story;
  - the candidates **expired**, and why;
  - the themes passed over as repeats.

  An editor can promote any held or expired candidate from the report.
- **Measured per story:**
  - repair rounds needed;
  - which checks failed;
  - editor edits (words changed);
  - time to approval;
  - reader time on page;
  - dead embeds after 30 days.
- **Kill switch:** an industry pauses when two drafts in a row are rejected for the same reason, until its profile is fixed.
- **Coverage is measured, not assumed:** every few weeks a person reads one topic cluster in full and compares it with what the writer chose, so the miss rate has a number.
- **Fairness and balance stay with a person**; no check replaces the approver.
- **A hand-labelled sample** (about 200 candidates across platforms, each marked "would a writer use it, and in which role?") measures each §6.1.1 signal's precision before any is promoted to a filter.
- **Editor edits feed back:** words changed, checks failed and rejection reasons per story tune the weights and the check lexicons.
- **Selection logs as labels:** a used post raises its author's track record; rejection reasons (promotion, listicle, link-only) tune the flags.

---

## 14. Decisions taken

| # | Question | Decision |
|---|---|---|
| 1 | Story length | **About 700-1,100 words** (revised 2026-12-04; was a 6-8 minute read) (§5.1). |
| 2 | Citation style | **The board's rule:** one mark per paragraph, listing every source ([2, 5]). Reasons are in §3.2. |
| 3 | New formats in `blog_formats.yaml` | **Parked** until the industry blogs are added to the board. |
| 4 | Alignment judge model (check 9) | **Added when this goes live**; until then, alignment is checked by hand. |
| 5 | Image model | **None for now** (revised 2026-12-04): covers and figures are drawn by code in the Kite style (§10). |
| 6 | Next industry | Done by hand in this order: Finance, Marketing, Hospitality, Data & Analytics, Legal, Education & Research. Candidates by posts kept: Design & Creative, Security & IT, Leaders & Founders. |
| 7 | Weekly volume | **Every format for every industry each week is a ceiling, not a target** (revised 2026-12-07): a format is written only where its required roles fill (§6.3, §6.5 step 7). |
| 8 | More than one good story in a format | **Score, then write, merge or hold:** up to 2 per format per week. Third and later candidates are held, ranked by score, and take next week's slots before new candidates. An editor is alerted after a second held week. Nothing is dropped silently (§6.2.1). |
| 9 | Writing standard | **`industry_blogs/WRITING.md`** is the single source for prose, headlines, choosing posts and the final read (2026-12-04). |
| 10 | Where stories live | **Shared database only**; no story files in the public repo (2026-12-04). The Finance, Healthcare and Retail files were removed (revised 2026-12-08). |
| 11 | Copy limit | **More than 5 consecutive words** shared with any source is refused, captions, title and dek included (was 8). |
| 12 | Headline process | **Twelve options from different approaches, held against a quality bar** (not a score), accuracy never traded; at most one number (§5.3). **Any title score the agent computes from the bar is neither stored nor shown, and a person still picks the title** (rule 2; Anooj, #723 review, 2026-12-07). |
| 13 | Source count on public cards | **Removed** (2026-12-04); shown on the signed-in Blogs tab instead (§11, §12). |
| 14 | Selection logs | **One per story**, every candidate with a decision and a reason; scratchpad today, database with the agent (§6.2). |
| 15 | This plan's home | **In the repo, beside WRITING.md** (revised 2026-12-08; it was outside the repo from 2026-12-04). The harvesting plan, still outside the repo, is `industry-ai-agent-plan.md`. |
| 16 | Choosing posts | **Gates, then ranked signals, then roles** (2026-12-07): structural gates only; relevance, substance, first-hand, originality, author track record, relative engagement, freshness as weights; keyword richness counts distinct terms for relevance only; each format fills required roles (§6.1.1, §6.3). |
| 17 | Setting the theme | **Code forms, qualifies, ranks and matches themes; a model may only propose a theme's name; a person approves the week's theme plan, with its evidence**, until acceptance is measured (§6.5, 2026-12-07). Coordination collapsed before counting; floors scaled to the pool; novelty by new development; no quota filling; an author cap. Embedding-based clustering only by a separate rule-2 decision. |

---

## 15. Before the agent runs: build order and open points

**Build order** (each step on Parvathi's word; nothing here spends until step 5):

1. **Store each source's text with the story** at ingest. This is the condition recorded for #705 in CLAUDE.md, and checks 5-8 in §8 depend on it.
2. **Move the scratch checks into `scripts/industry_blogs.py check`**: copying (more than 5 words), figures, platform rules, headline rules, set variety; the AI-phrase and rhythm audit as a warning.
3. **Store the validation records, selection log and coverage report** in the database beside each story, shown in Admin; build the author track record (§6.1.1) from the board's own history; hand-label the first sample of about 200 candidates (§13).
4. **Industry profiles** as `industries/<key>.yaml` (§4), replacing the three entries in the builder's module; **cover scene templates** for the code composer (§10).
5. **The writer agent**, after its own CLAUDE.md rule 2 entry is agreed in review, with every call in `spend_ledger` and a per-run ceiling. The alignment judge (check 9) is part of this step or follows it.

**Open points:**

- Who reads one topic cluster in full each cycle, to measure what the writer missed (§13).
- How long a source's text is kept with a published story once the post's own text is cleared by the harvest's retention setting (`industry-ai-agent-plan.md` §11).
- Whether the weekly "every format for every industry" rhythm (decision 7) still fits, given the hand-written rounds settled at 4-12 stories per industry.
- Whether Admin should show the twelve title options beside each draft, so an approver can swap the title without a rewrite.
