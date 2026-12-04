# Writing the AI in industries stories

How the stories under `industry_blogs/` are written (2026-12-04). The rules
`judge/industry_blogs.py` checks are separate: this file is about the prose, which
no check can judge. It exists because the first 29 stories, measured on
2026-12-04, shared one skeleton and the same handful of editorial tics, and a
reader who opens three of them notices.

The test for every paragraph: **would an experienced reporter on this beat have
written it, and would a reader in the industry learn something from it?**

## Voice by format

Each format sounds different. Pick the format for the material, then write in its
voice; do not pour every story into the same mould.

| Format | Voice | Shape |
|---|---|---|
| Field report | A reporter who has been in the room. Concrete, present tense, specific people and numbers. Opinions are rare and earned. | Opens on a scene or a case. Sections follow the reporting, not a list of lessons. Ends on what to watch. No checklist. |
| Field guide | A practitioner talking to a peer: direct, second person, practical. | Short sections a reader can act on. A checklist is welcome; an FAQ only if it answers something the body does not. |
| Tutorial | Step by step, imperative, exact. | Numbered steps. Checklist yes. |
| Explainer | Calm and clear. Mechanism first, terms defined once, one good analogy at most. | Builds understanding in order. A figure that shows the mechanism. An FAQ is fine if it answers what readers actually search. |
| Analysis | An argument. The thesis is in the first paragraph; evidence is weighed, including what cuts against it. | Sections advance the argument; a closing section states the conclusion and its limits. No checklist. |
| Debate | Two sides, each stated as its best advocate would state it, then a verdict with its reasons. | For / against / where we land. No checklist, no FAQ. |
| Myth vs reality | Brisk. Each claim stated fairly, then tested. | One section per claim. |
| Research radar, Roundup | A well-read colleague's briefing: what is new, why it matters, what is not yet proven. | Item by item. |
| Essay | One writer's considered view, first person plural allowed throughout. | Free shape. No boxes. |

## What to cut

- **Editorial tics.** Not "We think…", "Our view:", "We agree", "That is the right…",
  "The lesson is…", "Here is…", "useful", "simple", "blunt" at the end of
  section after section. State the judgement once, where it matters, in the
  format's own voice.
- **Formula attribution.** Do not open every source with "One X poster said…"
  or "A Reddit post…". Lead with what happened or what was found; name the
  platform where it helps the reader, once.
- **Filler and restatement.** A takeaways box that repeats the lede, an FAQ that
  repeats the body, a closing line that repeats the heading. Cut them.
- **Generic AI vocabulary**: delve, landscape, crucial, robust, seamless,
  leverage, unlock, harness (except "test harness"), pivotal, foster,
  transformative, game-changer, "it's worth noting", "in today's world",
  moreover, furthermore.
- **Even rhythm.** Vary sentence length on purpose. A paragraph of four
  15-word sentences reads as generated.

## What to keep

- Every figure carries where it came from, in the sentence.
- Unconfirmed claims say so, once, plainly.
- Posts from X and Reddit appear only as embeds; other sources are numbered
  references. No passage shares more than five consecutive words with a source.
- One "model picker" box per story at most, and only where it fits.
- Each story says it is not financial, medical, legal or investment advice where
  that applies, in the method note rather than in every section.
