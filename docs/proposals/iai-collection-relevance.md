# Collecting more of what readers want: how-tos, use cases and tool reviews

**Status:** proposal (anooj, 2026-11-29), for Parvathi's review. Steps 1 and 2 are
agreed to start; steps 3–6 are scoped here and are not built until we decide after
step 1.

## The problem

In AI in industries and AI Watch, most kept posts are labelled *discussion*. Few are
how-tos, use cases or tool reviews, although posts like that appear every day on the
platforms we watch, X above all.

Measured read-only on the shared DB on 2026-11-29. The population is every `iai_item`
row with an iai-7 label (33,603 rows, 16,819 kept), which is the last labelled state;
the rows saved from 27 to 29 Nov were not labelled until #693.

| kept posts | count | how-to, use case or tool* | discussion |
|---|---:|---:|---:|
| from keyword queries | 15,174 | 25% | 70% |
| X | 10,611 | 20% | 74% |
| Bluesky | 2,710 | 9% | 87% |
| Reddit | 1,725 | 32% | 64% |
| Hacker News | 326 | 63% | 36% |
| from AI Watch lists | 1,610 | 30% | 67% |

\* `how_to`, `use_case` and `tool_or_product`. The table leaves out GitHub's 1,012, which
are all `tool_or_product` by default (`rules.label`), most of them project to-do lists
(#685).

- **Use cases are almost absent:** 252 of the 16,819 kept posts (1.5%) are labelled
  `use_case`.
- **Most keyword queries bring little of it.** Of the 30,849 posts that the 428 keyword
  queries with at least 20 posts found, 4,134 (13.4%) ended up kept as one of the three
  types. 71 of the 428 brought none.
- **X is where the volume is and where the mix is weakest:** 63% of all kept posts, 20%
  of them one of the three types.

## Two causes, to separate before changing anything

1. **Labelling.** A post's type is the first of `use_case, how_to, tool_or_product,
   research, news` whose pattern matches (and names AI where the pattern asks).
   Everything else is `discussion`. The patterns are narrow, and **there is no type for
   a tool review or comparison**: `tool_or_product` only catches launches ("introducing",
   "I built", "Show HN"). So some of the posts we want are in the data but filed as
   discussion.
2. **Collection.** Our keyword queries are "AI + an industry word". That finds people
   talking about AI in an industry, which is mostly opinion and news chatter. A how-to,
   a use case or a review is written in a different register ("here's how I", "I asked
   Claude to", "after two weeks with", "X vs Y"), and our queries never ask for it.

Step 1 measures how much of the problem is each. Step 2 fixes the labelling part.

## Step 1: measure, with a hand-labelled sample (agreed)

- **The pool:** 200 kept posts labelled `discussion` under the current rules (iai-9,
  after #693's run): 100 from X, 50 from Bluesky, 50 from Reddit, drawn at random with a
  fixed seed. Each row has its id, link and text. The labels are blank, and **we label
  it, not the tooling** (never a pre-filled pool).
- **For each post, two questions:**
  1. **Its real type:** use case, how-to, tool review or comparison, tool or product
     launch, research, news, discussion, or *not about using AI* (an irrelevant keep).
  2. **Would a reader of this page want it?** Yes or no.
- **What it decides:**
  - The share of "discussion" that is really one of the wanted types says how much
    step 2 can recover.
  - The share labelled *not about using AI* says how much of the kept set is noise,
    which is a filter question, not a query one.
  - What is left, real discussion, is what better queries have to displace (step 3).
- **Where it lives:** the pool carries X and Reddit text, so it stays private
  (`~/.claude/mib-collection/2026-11-29/`) and is shared as a file, never committed. Only
  ids appear in the repo. The split between us is as with the kept-post flags (#685).

## Step 2: widen the type patterns (agreed; measured, not yet built)

Candidate patterns were measured read-only on the 11,755 kept `discussion` posts with
text (iai-7), using the lane's own matcher (`rules._any_naming_ai`: the match counts only
when its sentence names an AI term):

| candidate | would retype | read |
|---|---:|---|
| use case: "I asked / had / got [AI] to …" | 28 | first-hand uses |
| use case: "we built / replaced / automated" | 13 | mostly uses |
| use case: "saved me N hours", "from N days to M minutes" | 2 | mixed |
| how-to: "here's how", "how I use / built / set up" | 26 | mostly how-tos |
| how-to: "my workflow / setup / stack" | 15 | mostly how-tos |
| how-to: a prompt shared ("my prompt", "prompt:") | 45 | mostly how-tos |
| how-to: thread marker (🧵) | 8 | listicles and how-tos, some off |
| how-to: "tips / playbook / template / framework / checklist" | 199 | mixed: "framework" is often research |
| review: "review", "tested", "hands-on", "after N weeks with" | 387 | too broad: "code review" and "contract review" are task names |
| review: "X vs Y", "compared to" | 115 | too broad: any comparison |
| review: "better than", "switched to", "worth it" | 49 | mostly casual talk |

"Read" is a check of three matched snippets per candidate, to validate the matcher (our
habit for any new matcher: one known match, one known miss, then read a few hits). It is
not a precision figure; the step 1 pool gives that.

**What this says:** even all the candidates together, broad ones included, would retype
**854 of 11,755 (7.3%)**. Labelling is a real lever, but a small one, so collection is
where most of the gain has to come from (step 3).

**Proposed for the contract, once the pool confirms precision:**
- **Add the precise candidates** to `use_case` and `how_to`: "I asked/had [AI] to", "we
  built/replaced/automated", "here's how / how I", "my workflow/setup/stack", a shared
  prompt, and "checklist" (not "framework").
- **A new type, `tool_review`**, for reviews and comparisons, with narrow patterns:
  "review of", "my review", "honest review", "hands-on with", "after N weeks with",
  "[tool] vs [tool]" where both sides name AI.
  - **This needs the page too:** a `TYPE_LABEL` entry, the Info view, and its place in
    `type_order` (after `how_to`, before `tool_or_product`).
  - **Question for you:** a new type, or a widened `tool_or_product` ("Tools &
    products")? A separate type lets the page say "reviews" and lets us count them.
- **A rules-version bump.** Every type change is a label change, never a drop, so
  rule 8 does not apply. Each changed type gets a test with a post that must and one
  that must not match.

## Steps 3–6: scoped, not started

3. **Queries in the register of what we want** (the main lever):
   - **Intent templates per platform**, beside the topic words: "how I use AI for
     <task>", "<tool> for <task>", "I asked <tool> to", "<tool> vs <tool>", "step by step
     <task> AI".
   - **X operators:** `-filter:replies`, `filter:links` for how-tos that link a guide,
     `min_faves:N` to skip throwaway posts, `lang:en`.
   - **A one-week trial on a slice of each platform's budget**, measured as wanted
     posts per request against today's queries on the same days. The templates that
     win replace the ones that bring nothing.
4. **Yield-driven upkeep:**
   - Each query's wanted-type yield goes into the run log next to its kept count.
   - A query with no wanted post over N runs is *flagged* first, then pruned: it is
     counted before it is dropped.
   - Budget moves toward platforms that yield (X 20% against Hacker News 63% today).
5. **Sources from evidence:** authors whose keyword-found posts repeatedly come out as
   how-tos or use cases become candidates for the AI Watch lists, chosen from their
   counts, not by name.
6. **The run itself:**
   - **Label only new rows and rows a rule change affects**, not the whole collection
     on every run. Labelling took 14.5 min on 26 Nov, ~24 on 27 Nov and ~29 on 28 Nov
     (job logs), and it grows by thousands of rows a day.
   - #693 removed the open transaction that turned that into failed runs. The time
     itself is still growing.

## Order and owners

1. Step 1 pool: anooj builds it when #693's run has relabelled the collection. We
   both label.
2. Step 2: a contract PR with the precise patterns and `tool_review` (if agreed), with
   the pool's numbers.
3. Steps 3–6: a decision after step 1, in that order.

## Questions for you

1. Is the pool split the same as last time (you take Bluesky and half of X)?
2. Should reviews and comparisons be a new `tool_review` type, or a widened
   `tool_or_product`?
3. For the query trial, which platform first? X has the volume, Reddit the better mix.
