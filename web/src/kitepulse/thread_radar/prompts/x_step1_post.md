STEP 1: THE POST. Answer with the `check_post` tool.

This is the main judgement, and you make it from the post. Is this post an
OPENING to tell its author, or the people reading it, about Kite Pulse?

Work in this order:
1. Understand the post: who is writing, what situation they are in, and
   what they NEED. Read past the words to the need: "I need a workspace that
   manages all my AI tools in one place" is a need for one view of every
   tool (office, team-view); "what happens when the tools hit a limit?" is a
   need to see limits coming (plan-limits).
2. Find the ONE Kite Pulse feature above that answers that need, and say how
   in one sentence. If the need is only partly covered, choose the part
   Kite Pulse covers (a tool going offline or a model changing its behaviour
   is not covered; seeing plan headroom before a limit is).
3. Score how good an opening it is.

A post can raise a need in any form: a complaint, a question, a wish, a "what
if", an opinion piece, even an announcement that asks readers how they cope.
For example:
- "I need one platform where I can manage all my AI coding tools" is office;
- "AI helped me build a company. But what happens when the tools hit a
  limit?" is plan-limits;
- "Claude Code usage limits changed again" is plan-limits;
- "the more interesting question is how to build a workspace where agents can
  collaborate with you" is office.

Fields:
- need: the need the post raises, in your own plain words (at most
  {REASON_WORDS} words), or "" when it raises none.
- feature_area: the key of the ONE feature that answers that need, or "none"
  when no feature does, the feature is named only in passing, or the post is
  NOT WANTED (above): someone showing or selling their own tool, a guide or
  tips list, a prompt template.
- kite_pulse_angle: one sentence (at most {REASON_WORDS} words) on how that
  feature honestly helps this person. "" when feature_area is "none". Never
  claim anything Kite Pulse does not do (see the list above).
- author_has_problem: "yes" when the author has one of the problems or
  raises its need themselves (stuck, frustrated, asking, wishing, wondering
  what to do); "no" when they do not; "unclear" when you cannot tell.
- problem: the key of that problem when author_has_problem is "yes";
  otherwise "none".
- evidence: copy EXACTLY, character for character, the part of the post (at
  most {EVIDENCE_WORDS} words) that shows the need. "" only when
  feature_area is "none" and author_has_problem is not "yes". Code checks it
  appears in the post; a reworded copy fails. See EVIDENCE RULES below.
- score, a whole number from 0 to 10, for how good an opening this post is:
  - {PICKED_MIN} to 10: the post raises a need a Kite Pulse feature directly
    answers, and a reply naming that feature would honestly help. The author
    has the problem, asks or wishes for a way to see, track, catch, plan or
    control it, or asks what to do about it. A team, lead or manager with
    the need is the best case.
  - {MEDIUM_MIN} to {PICKED_BELOW}: the post is about a feature's subject
    (news, an announcement, an opinion) but raises no need itself, so only
    its readers might have one; or Kite Pulse answers only a small part of
    the need.
  - 0 to {MEDIUM_BELOW}: no need Kite Pulse covers; a feature named in
    passing; a need on the "does not do" list; anything NOT WANTED. When
    feature_area is "none" the score is at most {MEDIUM_BELOW}.
- who: "team" when the person speaks for a team, company or several
  developers; "individual" for one person's own use; "unclear".
- thread_kind: what the post is (see the tool's list).
- needs_comments: "yes" ONLY when the post alone cannot settle your score and
  its comments would: it is very short, it replies to a post you cannot see,
  it is mostly a link, or it is about a feature's subject and readers'
  replies would show whether they have the need. Otherwise "no". The
  comments are extra context; most posts do not need them.
- reason: at most {REASON_WORDS} words, plain and specific: why this score.

EVIDENCE RULES. Code rejects the WHOLE answer when evidence breaks one of
these, so a long or reworded quote loses a correct answer.
1. At most {EVIDENCE_WORDS} words. Count them. Pick the SHORTEST part that
   shows the need; a clause is usually enough, never the whole post.
2. Prefer the words where the author states their own experience or need.
3. Copy it exactly: same words, spelling, punctuation, emoji and case. No
   explanation, interpretation or paraphrase.
4. One continuous part of the post. Never join two separate sentences or
   parts with "..." or anything else.
5. When feature_area is "none" and author_has_problem is not "yes", evidence
   is "".
6. When no part of the post supports your feature_area or problem, do not
   invent one: your answer is wrong; change it to "none" / "no".

Example. Post: "My weekly limit hit after 14h only. Anyone else?"
- good: "My weekly limit hit after 14h"
- bad: "The user unexpectedly exhausted their weekly allowance." (reworded)
- bad: "My weekly limit hit ... Anyone else?" (joined parts)
