# Writing the AI in industries stories

How the stories under `industry_blogs/` are written (2026-12-04). The rules
`judge/industry_blogs.py` checks are separate: this file is about the prose, which
no check can judge. It exists because the first 29 stories, measured on
2026-12-04, shared one skeleton and the same handful of editorial tics, and a
reader who opens three of them notices. The language rules below follow the team's
"Human Editorial Writing System" brief (2026-12-04).

The test for every paragraph: **would an experienced reporter on this beat have
written it, and would a reader in the industry learn something from it?**

Never trade accuracy, clarity or usefulness for sounding human. Natural writing is
not the same as imperfect writing: no planted errors, slang or fragments.

## Voice by format

Each format sounds different. Pick the format for the material, then write in its
voice; do not pour every story into the same mould. The structure comes from the
format, the topic, the reader, what they searched for and how much evidence there
is, never from a template of intro, benefits, challenges, future, conclusion.

| Format | Voice | Shape |
|---|---|---|
| Field report | A reporter who has read everything the people in the room posted. Concrete, specific people and numbers. Opinions are rare and earned. | Opens on a scene taken from a source. Sections follow the reporting, not a list of lessons. Ends on what to watch. No checklist. |
| Field guide | A practitioner talking to a peer: direct, second person, practical. | Short sections a reader can act on. A checklist is welcome; an FAQ only if it answers something the body does not. |
| Tutorial | Step by step, imperative, exact. | Numbered steps. Checklist yes. |
| Explainer | Calm and clear. Mechanism first, terms defined once, one good analogy at most. | Builds understanding in order. A figure that shows the mechanism. An FAQ is fine if it answers what readers actually search. |
| Analysis | An argument. The thesis is in the first paragraph; evidence is weighed, including what cuts against it. | Sections advance the argument; a closing section states the conclusion and its limits. No checklist. |
| Debate | Two sides, each stated as its best advocate would state it, then a verdict with its reasons. | For / against / verdict. No checklist, no FAQ. |
| Myth vs reality | Brisk. Each claim stated fairly, then tested. | One section per claim. |
| Research radar, Roundup | A well-read colleague's briefing: what is new, why it matters, what is not yet proven. | Item by item. |
| Essay | One writer's considered view, first person plural allowed throughout. | Free shape. No boxes. |

## The story template

Every story has the same parts; the format decides their order, how many sections
there are and whether a checklist belongs (see "Voice by format"). The parts are
stored as one record (`judge/industry_blogs.py` `FIELDS`), and the check at
ingest refuses a story missing any of them.

| Part | What it is |
|---|---|
| Hook | One line above the title: who the story is for and why now. Never repeats the title. |
| Title and accent | The headline and its second, coloured line, which turns it (see "Headlines"). |
| Dek | One or two sentences: what is in the story and its strongest evidence. |
| Header style | One of six: classic, split, italic, watermark (with a word behind the title), marker (with a highlighted phrase) or boxed. Neighbouring stories in an industry use different styles. |
| Cover | A Kite-style scene drawn in SVG: people, a robot and the story's objects, at most three short labels, never a real person, brand or document that could pass as real. Its alt text says what is in it. |
| Lede | The opening paragraph: the strongest documented scene or fact, where the title pays off (see "Openings"). |
| Sections | Four to six, each with a specific heading (see "Developing a section"). |
| Embeds | X and Reddit posts as the platforms' own embeds, each with a one-sentence caption in our words, placed beside the paragraph that reports it. Their number varies by story. |
| Figure | One, drawn as a dark panel: a flow of four or five steps, a two-column comparison, a table or a row of figures, each figure from a source. |
| Tool box | One box offering the board's model picker for the industry's work, placed where it fits the story. |
| Checklist | Tutorials and field guides only: four to eight things the reader can do, with a title worded for the story. |
| References | Other sources, numbered, with platform, title and date, and a note on how the story was made. |
| Related | Up to three stories from the same industry to read next. |

## Headlines

A story has four lines of headline: `hook` (the line above the title), `title`,
`accent` (the second, coloured line) and `dek`. They decide whether anyone reads on.
The aim is a headline that earns attention through relevance, insight, specificity
and curiosity, never through manipulation or a promise the story cannot keep.

### What the title must do

- **Say why the story matters to its reader**, and to a recognisable reader: a
  teacher, a small-firm lawyer, a data analyst. A title that could sit on hundreds of
  unrelated articles is wrong.
- **Carry a hook from the story itself**: a specific number, a scene, the question
  the reader is already asking, a contradiction, or a verdict. "27 tasks from the AI,
  one accountant to do them" beats "AI in the accounting department".
- **Open a gap without hiding the subject.** The reader should know what the story
  is about and still want the answer. No withheld subject, no "you won't believe".
- **Pay off in the first paragraph**, and promise only what the body delivers. Every
  number in a headline appears in the body with its source.
- **At most one number**, and only when it is the most telling fact. Never round up,
  stretch or sharpen a finding to make it fit: a claim, a preprint or one poster's
  estimate is labelled as such in the title too.
- **Read naturally aloud.** Short, concrete words; no keyword squeezed in; no
  robotic phrasing.

### Choose the approach from the material

Draft several titles using different approaches, not variations of one. The
approaches:

| Approach | What it does | Use it when |
|---|---|---|
| Curiosity | opens a knowledge gap the story closes | the story has a reveal |
| Problem | names a frustration or mistake the reader has | the story solves it |
| Contrarian | challenges an accepted view | the evidence in the story supports the challenge |
| Benefit | makes the practical value plain | tutorials and guides |
| Data | leads with a finding | the figure is verified and telling |
| Question | asks what the reader is already asking | the story answers it |
| Comparison | sets two options or views side by side | the story is a decision or trade-off |
| Insight | surfaces an overlooked detail or implication | the story's value is a detail others miss |
| Experience | leads with a documented case | a named, sourced case carries the story; never an invented one |
| Future | says what a verified development means for a reader | the development has happened |

How each format usually leans:

| Format | Title should |
|---|---|
| Field report | lead with the strongest documented scene or case |
| Field guide | name the result the reader gets, or the situation they are in |
| Tutorial | name the practical result |
| Explainer | make the question plain, often as the question itself |
| Analysis | state the finding or the trade-off |
| Debate | state the dispute fairly; the accent can hint at the verdict |
| Myth vs reality | quote or name the belief being tested |
| Research radar | say what was found and for whom, straight; no curiosity device |

### What to avoid

- **Generic structures**: "Everything you need to know about…", "The ultimate
  guide to…", "10 amazing ways to…", "The complete beginner's guide to…", "Why X
  is changing the world", "The future of X: what you need to know", "X explained: a
  comprehensive guide". Allowed only when they really are the strongest angle, which
  in these stories they almost never are.
- **Hype words**: mind-blowing, shocking, insane, revolutionary, unbelievable,
  must-read, game-changing, secret revealed. Also any manufactured urgency, fear,
  controversy or excitement. If a source uses such a word, the title does not.
- **A curiosity device on news.** A research radar item or a straight development
  needs plain reporting.
- **A shared shape across an industry.** No two stories in one industry share a
  headline shape. Put the industry's titles side by side before publishing. On
  2026-12-04 four of the seven finance titles had the same shape ("AI does X now. /
  People still do Y."), the cross-story repetition a reader notices first. Vary the
  approach across a set as well as the shape.

### The other three lines

- **The hook (above the title)** frames who the story is for and why now, in one
  line. It does not repeat the title.
- **The accent turns the title**, adding what the title held back: the catch, the
  answer, the stakes, or the format ("A field guide to…", "Four claims about…,
  tested" — but not the same accent wording twice in an industry). It never restates
  the title in other words.
- **The dek says what is in the story and its strongest evidence**, in one or two
  sentences, without reusing the title's words.
- **Section headings are specific and descriptive.** Read as a contents list, they
  should tell the story. Not "Introduction", "Key challenges", "The future",
  "Conclusion"; not every heading in the same grammatical pattern; not a heading
  created only to hold a keyword or lengthen the story. Two stories of the same
  format do not reuse a heading set ("The case that…", "The verdict").

### Search

- **Name the primary search term** before writing: what would this reader type?
- **Use it once, where it reads naturally**, in the title, accent or dek, and keep
  the reader's search intent: a "how do I" reader gets a guide, not an opinion.
  Never stuff it in, and never trade a good title for an exact-match keyword.
- **The title must make sense on its own**, in a search result or a shared link,
  with no other context. Prefer a clear, descriptive title to vague curiosity bait.
- A story has one `title`, so today it serves both the page and search. A separate
  search title would need a new field in the story schema; until then, if the
  editorial title is too oblique to be found, the accent or dek carries the plain
  search phrasing.
- A heading that sounds like a query nobody would say aloud is wrong.

### How to arrive at the best title

The goal is the best title the story can have, not a number. These steps exist to
stop the first idea from becoming the headline by default.

1. Read the whole story first. Write down its central insight, its reader, the
   reader's search intent, and what makes it worth reading that others on the topic
   are not.
2. Draft options from different approaches above (the writer agent drafts twelve; by
   hand, at least five). Rewrite weak ones rather than keeping them as filler.
3. Hold each option against what a good title needs, roughly in this proportion of
   attention:

   | What to weigh | Share |
   |---|---|
   | Curiosity: a reason to read on | 20 |
   | Relevance to the intended reader | 20 |
   | Specificity to this story | 15 |
   | Accuracy to the story | 20 |
   | Natural, human phrasing | 15 |
   | Findable in search | 10 |

   Read it as a bar, not a contest: a title that would fall short of about 80 of the
   100 is not good enough yet, and **accuracy is never traded**: a title that
   overstates the story is out, however strong it is otherwise. The proportions are an
   editorial guide, not a click prediction, and no figure is recorded or shown.
4. Shortlist the best three, then choose. Note which was the strongest overall, the
   strongest for search and the strongest for curiosity; when they differ, the
   chosen title takes the overall winner and the accent or dek takes the search
   phrasing.

### Final check, read aloud

- Would this reader have a reason to click, and is the promise kept in the first
  paragraph?
- Does it sound natural, or like a mass-produced AI headline?
- Is it specific to this story, or could it head a hundred others?
- Is anything exaggerated: a number, a claim, a word?
- Is the search term there naturally, and does the title stand alone?
- Does it speak to the intended reader rather than everyone?
- Set beside the industry's other titles, does it repeat a shape or an approach?

## Openings

Start with an observation, a real problem, a specific development, a surprising fact,
a question the reader really has, or a direct answer. Never with:

"In today's rapidly evolving world…", "In the ever-changing landscape of…", "In the
digital age…", "Have you ever wondered…", "Imagine a world where…", "When it comes
to…", "In recent years, we have witnessed…", "Let's dive into…".

## What to cut

- **Generic AI vocabulary**: delve, unleash, unlock, seamless, robust, pivotal,
  testament, landscape, revolutionise, game-changing, cutting-edge, harness (except
  "test harness"), tapestry, foster, transformative, leverage, crucial, furthermore,
  moreover, in conclusion, it is worth noting, at the end of the day, in today's
  world. Not forbidden outright: use one only when it is the most accurate word.
- **Editorial tics.** Not "We think…", "Our view:", "We agree", "That is the right…",
  "The lesson is…", "Here is…", "useful", "simple", "blunt" at the end of section
  after section. State the judgement once, where it matters, in the format's voice.
- **Formulaic transitions**: "Moving on…", "Now that we understand…", "Another
  important aspect…", "With that being said…", "This brings us to…". Let the ideas
  connect; not every paragraph needs a bridge.
- **Formula attribution.** Do not open every source with "One X poster said…" or
  "A Reddit post…". Lead with what happened or what was found; name the platform
  where it helps the reader, once.
- **Filler and restatement.** A takeaways box that repeats the lede, an FAQ that
  repeats the body, the same point made again in new words in a later section, a
  closing line that repeats the heading. If an idea takes two paragraphs, it gets
  two, not six.
- **Artificial conclusions.** The ending never summarises every heading. End on an
  implication, a recommendation, an open question, a verdict or what to watch.
- **Brochure tone.** No praising products, companies or trends. Name limitations and
  disagreements wherever they exist. The one exception is the closing section of a
  Kite Pulse story (below), and even there the product facts are stated plainly,
  not praised.

## Kite Pulse stories (1-2 in every 5)

Since 2026-12-14 (anooj; `contract/kite_pulse_mix.yaml`), one or two of every five
stories stored here are Kite Pulse stories. Kite Pulse is the company's product: a
platform-management system that monitors a team's accounts on AI coding platforms
(usage, tokens and cost, plan limits, seats and shared accounts, where work stalls).
Never call it a coding tool.

- **Problem first.** The story is about a real problem in its industry that Kite
  Pulse solves, told from the posts like any other story: a team hitting plan
  limits mid-task, AI spend nobody can split by project, one seat shared by
  several people, AI-assisted work that stalls unseen. If the industry's posts
  carry no such problem, the story is not a Kite Pulse story.
- **One closing section, and only there.** The last `<h2>` section, before the
  reference list, has a heading that names Kite Pulse and says how it handles the
  problem. It gives no web address: Kite Pulse has no public site. Kite Pulse is
  named nowhere else: not
  in the hook, title, dek, cover description or any earlier section. That section
  is at most 30% of the story's words.
- **Product facts from the overview only.** Every claim and figure about Kite Pulse
  comes from `web/src/kitepulse/docs/Kite Pulse — Complete Product Overview.md`.
  Code checks every figure in the closing section against that file.
- **Which story, when.** `scripts/industry_blogs.py check` checks each story's
  shape. `ingest` also counts the last four stored stories (pending or approved)
  and then this batch in its order, and refuses the batch if it would leave a run
  of five with no Kite Pulse story, or with more than two. Plan the batch so the
  count holds before you write it.
- **No real problem fits? Skip the slot, never stretch one.** When the count says
  the next story must be a Kite Pulse story but no industry's posts this week carry
  a problem Kite Pulse really solves, do not bend a problem to fit the product. Skip
  the slot and say why:
  `python scripts/kite_pulse_skip.py record --section industry_blogs --reason "..."
  --by <you> --dsn <the database the stories are stored in>`. The count treats the
  skip as meeting the minimum (never toward the maximum of two), so the next story
  may be written without Kite Pulse. A skip is refused when there is nothing to
  skip. `... list --section industry_blogs --dsn <url>` shows the recorded skips.
  A skip is better than a weak product story (Parvathi, #752 review).
- **Every page and card says so.** A Kite Pulse story's card and its page carry a
  note that it ends on our product (`web/src/kitePulseNote.js`), from the same test
  the count uses; nothing to set by hand.

## Rhythm

- Mix short, medium and long sentences on purpose. A paragraph of four 15-word
  sentences reads as generated.
- Vary paragraph length. No run of one-line paragraphs, and no paragraph that reads
  as a standalone definition.
- Not every sentence in subject-verb-explanation order.
- Active voice by default; passive where the result matters more than the actor.

## Developing a section

Before writing each section, answer: what does the reader need to understand here,
what has already been said, what does this section add, what evidence makes it
convincing, and why should the reader care. A section that adds nothing new is cut,
not reworded.

## Evidence and honesty

- Prefer concrete material: real cases from the sources, actual use, alternatives
  compared, limits and trade-offs, why something works and not only what it does.
- Every figure carries where it came from, in the sentence.
- Keep fact, report and opinion apart. Most of our sources are people's posts, so a
  claim from one is what someone **reported**, not an established fact, and the
  sentence says so. Unconfirmed claims say so, once, plainly.
- Source priority, where the material allows: original research and primary
  sources, official documentation, recognised industry reports, credible expert
  analysis, reliable secondary publications. Check dates and context, and keep the
  source's meaning.
- **Never fabricate** experiences, customer stories, quotations, research findings,
  statistics, case studies, product capabilities or first-hand observations. No
  "we tested" or "we found" unless we did. A scene in a lede comes from a source and
  is attributed. No invented illustrative numbers either: "right 98 times in 100"
  reads as data.
- Where the evidence runs out, say so rather than filling the gap.
- Posts from X and Reddit appear only as embeds; other sources are numbered
  references. No passage shares more than five consecutive words with a source.
- One "model picker" box per story at most, and only where it fits. Internal links
  only where they help the reader.
- Each story says it is not financial, medical, legal or investment advice where
  that applies, in the method note rather than in every section.
- The method note says how the story was made. Writing to a human standard is the
  aim; hiding how a story was written is not. Do not write for an AI detector.

## Across stories

Do not reuse an opening, a heading sequence, a paragraph rhythm, an example or a
closing pattern from another story in the same industry. Some stories want a scene,
others a direct answer, a table, a walkthrough or a case. Before publishing a set,
read the openings, titles and endings of all of them together.

Four habits held the 29 revised stories back (measured 2026-12-04), so check them
across every set:

- **Endings.** At most one story per industry ends on "what to watch" or "the
  number that would settle it". Others end on a recommendation, a verdict, an open
  question, an implication or a plain closing observation.
- **Layout.** Not every story carries 6-8 embeds at even spacing. Use fewer where a
  few posts carry the story, group them where a comparison needs it, and vary the
  number of sections.
- **Length.** Cut 15-20% after the first draft. A field guide runs about 700-900
  words; nothing passes about 1,100 unless the material needs it.
- **Pictures.** Every story has a Kite-style cover and Kite-panel figures.

## Choosing the posts

How sources are gathered, checked and chosen for each story, written down on
2026-12-04 and extended on 2026-12-07 so the manual process and the planned writer
agent work to the same rules. The full design, with the agent's steps, is in the
blog writer plan; this is the version a writer works from.

**The pool.** Every `iai_item` the harvest kept for the industry
(`domains @> '{<key>}'`, `verdict = 'kept'`, no `canonical_of`), plus posts another
industry kept whose `also_matches:<key>` flag names this one, marked as
cross-tagged. It covers the harvest window (`contract/industry_ai.yaml`), and only
while a post's text has not been cleared under the retention rules.

**Every post is sorted first.** Each pool post goes to a topic or to "unassigned",
and the unassigned bin's most-engaged posts are read for themes the topics missed.
A topic made mostly of X posts is sampled before it counts as a story.

**How a theme is chosen, by hand today.** Snapshot the industry's pool; survey the
most-engaged and ordinary posts per platform; write five or six topics as term
patterns and assign every post to one or to "unassigned"; read the unassigned bin
for missed themes; sample noisy X-heavy topics before counting them; read each
topic's best posts in full. A topic becomes a story when it has first-hand, specific
material for a format, does not overlap a written story, and gives the industry a
different format; the material decides how many stories an industry gets.

**Once automated** (the blog writer plan has the detail), code sets the theme:
duplicates and shared-link copies are collapsed before anything is counted; topics
form around shared links and named entities first, with editor-kept synonyms, then
shared phrases; a theme qualifies only with enough independent voices on two
platforms (floors scaled to the industry's size), a low promotional share, enough
first-hand posts, one meaning, relevance to the industry's readers, and a format whose
roles it fills; a covered theme returns only when something new has happened;
ranking puts reader relevance and substance first, engagement last and per platform,
with an event and evergreen mix, a cap per author and room for new authors; formats
are written only where their roles fill, never to fill a grid; and a person approves
the week's theme plan, seeing its evidence, before any drafting. A model may only
propose a theme's name. Two routes are planned but not yet designed: a story on **one post** (it must
add context, never retell the post) and a topic **commissioned by an editor** (the
same checks; a gap is reported rather than filled with a thin story). Once the
writer is automated, each story keeps a **decision log**: the themes considered, the
format chosen and why, how the story started, the roles filled and the post in each,
every candidate's check results, the title options and the approver's decision.

### Checking each post: the baseline

Each candidate is checked in two layers, and the result is written in the
selection log beside it.

**Gates, which rule a post out.** Only structural tests, safe without measuring:
the post is kept and not a duplicate; its text is present (not cleared, not a
`[removed]` placeholder) and long enough to report from; its platform is allowed
(below); it falls inside the story's window, with at most one older anchor.

**Signals, which rank the posts that pass, and never rule one out until measured**
(CLAUDE.md rule 8). In this order:

1. **Relevance.** About the theme, not a passing mention: several distinct theme
   terms in the body itself, an AI term close to an industry term, the theme in the
   opening lines.
2. **Substance.** Specifics a reader can use: a number with its context, steps, a
   named tool or model, a real failure or decision, a link to the original page. A
   post that is only a title and a teaser is "thin" and is reported no further than
   its opening.
3. **First-hand.** A practitioner describing their own use ranks above commentary,
   and both above promotion.
4. **Originality.** The first or fullest version of a story, not a repost, a quote of
   another post or a link with no comment.
5. **The author's record on this board**, not their reach: how often their posts are
   kept, first-hand, promotional, or used in approved stories. Followers and
   verification badges are not credibility.
6. **Engagement, relative and last.** Compared with the platform's and the author's
   usual posts; saves and replies count for more than likes. It breaks ties and
   never outranks substance. Popular hype loses to a careful post with few replies.
7. **Freshness.** Mostly recent; evergreen formats can lean on an older anchor.

**Keyword richness is not a quality signal.** How many distinct theme terms a post
uses helps show it is relevant; how densely it repeats them shows nothing. The most
keyword-rich posts in every pool were lists of tools, prompt packs and hiring ads,
so list-shaped, link-heavy text is marked and ranked down.

**Flags lower a post's rank; they never remove it**: promotion, affiliate, hiring,
support chatter, market chatter, a reply fragment, `heavy_poster`,
`ai_far_from_industry`. A flagged post that is used is labelled in the story (a
vendor's own figures, one poster's estimate) and noted in the log. At most one
maker's post per product. Personal accusations and unverifiable anecdotes are left
out.

### Filling the roles of a format

The material decides the format; the format decides which posts it needs. Each
format has roles, a story is written only when its required roles (in bold) can be
filled, and each role takes the best candidate by the order above. A post fills one
role, in one story.

| Format | Roles |
|---|---|
| Field report | **an opening first-hand scene**; **2+ supporting cases** from different settings and platforms; a context figure |
| Field guide | the reader's situation; **one practitioner source per practice**; **a failure or risk** |
| Tutorial | **the anchor procedure** (the most exact steps); sources that confirm or warn about steps |
| Explainer | the question readers ask; **the mechanism** (the most detailed source); **a limit or failure** |
| Analysis | **the primary source of the development**; facts; **a reaction against** |
| Debate | the framing; **the strongest case for**; **the strongest case against** (the strongest, not the most popular) |
| Myth vs reality | per claim: **the claim as people state it** and **a stronger source that tests it** |
| Research radar | per item: **its primary source**; a caveat |
| Roundup | per tool: an independent user before the maker; one common test |
| Essay | 3+ grounding sources; **one that challenges the view** |

### Before writing: verify what was chosen

- Read every chosen post **in full**, never an excerpt. A cut-off text has twice hidden
  the point of a post (a satire's punchline, a trading context).
- Note each number, date and name with where it sits in the source; a figure not in
  the text is not used.
- Separate what a post quotes from what its poster adds ("the poster quotes X: ...;
  the poster adds: ...").
- Take a pronoun only from the source; otherwise the name, the role or "they".
- Note the kind of source (vendor, self-reported, preprint, estimate, satire) and the
  exact engagement, so the story can state both correctly.
- Where a post reports a study, repo or company page the board holds, use that page.

### After writing: what each story is checked for

Every sentence maps to the sources it relies on. A story is not stored when it
shares more than five words in a row with a source (captions, title and dek
included); uses a number no source gives; makes a claim from an X or Reddit post it
does not embed; describes replies nobody read ("the thread", "commenters"); claims
reach without a count ("widely shared", "dozens"); generalises past its sources
("most", "everyone"); gives a pronoun no source states; or blurs a quoted person
with the poster. Sentences that rest on general knowledge rather than a source are
listed for the approver.

**Platform rules.**
- X and Reddit appear only as the platform's own embed, never quoted, with a caption
  in our words.
- Bluesky, GitHub, Hacker News, dev.to and other sources are numbered references.
- Instagram is not used: its posts are mostly images with short captions.

## Known gaps in choosing posts, and how the writer agent closes them

Found on 2026-12-04 while writing by hand. The manual process works around them;
the automated writer must close them in code, because a model asked to "be thorough"
is not a control. None of these replaces the person who approves each story.

| Gap today | Why it matters | How the writer agent closes it |
|---|---|---|
| Most X posts are never read; only keyword matches are. X is 80-90% of each pool. | A strong post phrased differently, or on a topic nobody searched, is missed. | Code clusters the whole pool by topic before writing, so every post lands in a cluster or an "unclustered" bin. The writer works from clusters, and each run reports the pool size, how many posts were clustered and how many the writer was shown. |
| Only the industry's own tag is used. | A text-to-SQL thread tagged `engineering` never reaches Data & Analytics. | The pool also takes posts whose `also_matches:<key>` flag names the industry, marked as cross-tagged. |
| `heavy_poster` and `ai_far_from_industry` posts are dropped by hand. | The flag has no measured error rate; it once removed a news account a story needed. | The flags lower a post's priority and never exclude it (CLAUDE.md rule 8, a weight before a gate). The log records that a used post was flagged. |
| No record of what was considered and rejected. | Nobody can check coverage afterwards. | Each story stores a selection log: every candidate in its cluster, used, cited or rejected, with a one-line reason. Admin shows it beside the draft. It lives in the database, never in the repo. |
| Copy, number and headline checks run from scratch scripts. | `scripts/industry_blogs.py check` cannot see a source's words, because a story stores only links. | Store each source's text with the story first (the condition already recorded for #705 in CLAUDE.md). Then the check refuses: a run over five words shared with a source; a number not in the sources; X or Reddit text outside an embed; a headline with more than one number. The AI-phrase and rhythm audit runs as a warning only. |
| Variety across an industry's set depends on one writer's memory. | Formats, endings and headline shapes repeat. | Code checks each industry's set: no repeated format, at most one "what to watch" ending, no shared headline shape. The rules sit in a versioned file, not in a prompt. |
| Old posts fall out of the 90-day pool and their text is cleared. | An evergreen story cannot draw on an older, better post. | Accepted: a story uses only text that is still stored. The pool size and window are printed on every run. |

**What stays with a person.** Whether a story represents its sources fairly, and
whether it is balanced. The selection log and the stored source text make that
review faster, not unnecessary. Coverage is measured, not assumed: every few weeks a
person reads one cluster in full and compares it with what the writer picked, so the
miss rate is known.

**Before the writer agent runs.** It is a new language-model caller, so it needs its
own recorded entry in CLAUDE.md rule 2, agreed in review, and its spend recorded in
`spend_ledger`. It also needs the stored source text above, or the checks have
nothing to check against.

## Final read

Read the whole draft once more as an editor and rewrite whatever fails:

- Does the opening sound generic?
- Is any paragraph filler, or any idea repeated across sections?
- Are any transitions forced?
- Does it say something a reader in the industry did not already know?
- Are the examples specific and relevant?
- Is it too polished or too uniform?
- Is any claim unsupported?
- Does it answer the reader's actual question?
- Would an experienced editor publish it?

None of this list appears in the story.

## Brief for the writer

The instruction each story starts from. Today a person gives it to Claude Code with
the posts; the writer agent will receive the same brief as its prompt, with the
research pack in place of the posts.

```
Write one story for Blogs -> AI in industries.

Industry: {industry name}. Reader: {who reads this industry's stories and what they care about}.
Format: {format}. Topic: {the theme the chosen posts share}.
Posts: {the posts chosen for this story, each read in full: platform, link, date, text,
       the role it fills in this format, its kind and exact engagement}.

Follow industry_blogs/WRITING.md. In particular:
- Report only what the posts say. No invented scenes, reactions, numbers or examples.
- Map every sentence to the posts it relies on; mark any that rest on general knowledge.
  Never describe the replies to a post; only the post is in front of you.
- A claim from an X or Reddit post needs that post embedded. Embed it with a
  one-sentence caption in your own words; never quote it.
- GitHub, Hacker News, dev.to and Bluesky posts are numbered references.
- Name each source's kind where it matters: a vendor's own figures, a preprint, one
  poster's estimate, a promotional post.
- A pronoun only where the post states it; otherwise the name, the role or "they".
- Scope every general statement to the posts ("the lawyers in this guide").
- Your own words throughout: no more than five words in a row from any source,
  captions, title and dek included.
- About 700 to 1,100 words. Vary sentence and paragraph length. Cut 15-20% after the
  first draft.
- Write in this format's voice and shape. Do not end on "what to watch" if another
  story in this industry already does.

Headline: note the central insight, the reader and what they would search for. Draft
twelve titles from different approaches, hold each against the bar in "Headlines",
keep accuracy above everything, and choose. At most one number. No shape another
title in this industry already uses.

Return: hook, title, accent, dek, a cover scene, the lede and sections with their
headings, the embeds with captions, one figure, a checklist only for a tutorial or
field guide, and the numbered references.
```

**Before the story is stored**, the person (later, code) runs the copy check against
every source, the AI-phrase and rhythm audit, and a render of the cover, figure and
page; writes the selection log; and reads the full draft once more against "Final
read". The story is then stored waiting for approval.
