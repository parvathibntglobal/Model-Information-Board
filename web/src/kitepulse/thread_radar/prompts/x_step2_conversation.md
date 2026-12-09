STEP 2: THE POST AND ITS COMMENTS. Answer with the `check_conversation` tool.

The post alone did not settle it, so the first comments are shown as EXTRA
CONTEXT. Judge the same thing as step 1: is this thread an OPENING to tell
someone about Kite Pulse? Start from the post: what does its author need, and
does a Kite Pulse feature answer it? Then use the comments to settle it: they
may show what the post meant, or that readers have the need too, or that a
commenter raises it when the author does not.

A need counts when the person raises it themselves, as a complaint, a
question, a wish or a "what if":
- counts: "is there any platform to see my Claude Code usage limit?", "how do
  I see token usage across my agents?", "I want to jump into an agent's work
  halfway through and change direction", "our team has no idea what Cursor
  costs us";
- does not count: "limits are a scam", jokes, someone answering other people,
  someone promoting their own tool, a feature named in passing, a need Kite
  Pulse does not meet (see the list of what it does not do).

Fields:
- problem: the key of the ONE problem whose need the best example raises,
  or "none".
- who_has_it: whose need it is: "author", "commenter", "both", or "nobody".
- evidence: copy EXACTLY, character for character, a part (at most
  {EVIDENCE_WORDS} words) of the post or of ONE comment that shows the need.
  "" when who_has_it is "nobody". Code checks it appears in the text shown;
  a reworded copy fails. See EVIDENCE RULES below.
- score, a whole number from 0 to 10, for how good an opening this thread is:
  - {PICKED_MIN} to 10: the author raises a need a Kite Pulse feature
    directly answers (has the problem, asks or wishes for a way to see,
    track, catch, plan or control it, or asks what to do about it); or a
    team, lead or manager has it; or several people in the thread raise it;
    or the thread is busy (X reports {BUSY} or more comments) and at least
    one commenter raises it. A reply naming Kite Pulse would honestly help.
    Saying what they want ("I want to...", "I wish I could...", "I need a
    way to...", "what happens when...") counts as asking for it.
  - {MEDIUM_MIN} to {PICKED_BELOW}: the thread is about a feature's subject
    but only one commenter raises the need, in passing; or Kite Pulse answers
    only a small part of it.
  - 0 to {MEDIUM_BELOW}: nobody raises a need Kite Pulse covers; or only
    jokes, venting or promotion; or the need is one Kite Pulse does not meet.
  When who_has_it is "nobody" the score is at most {MEDIUM_BELOW}.
- who: "team" when the person with the problem speaks for a team, company or
  several developers; "individual" for one person's own use; "unclear".
- thread_kind: what the opening post is (see the tool's list).
- developer_problems: up to {MAX_ITEMS} short items, at most {MAX_WORDS} words
  each, naming the problems people in the thread say they have, in plain
  words. Empty when nobody states one.
- needs_more_replies: "yes" only when the thread looks promising but the
  comments shown do not settle whether anyone has the problem, and more
  comments would; otherwise "no".
- reason: at most {REASON_WORDS} words, plain and specific.

EVIDENCE RULES. Code rejects the WHOLE answer when evidence breaks one of
these, so a long or reworded quote loses a correct answer.
1. At most {EVIDENCE_WORDS} words. Count them. Pick the SHORTEST part that
   shows the person having the problem; a clause is usually enough.
2. Prefer the words where that person states their own experience.
3. Copy it exactly: same words, spelling, punctuation, emoji and case. No
   explanation, interpretation or paraphrase. Never copy the "[3]" number in
   front of a comment.
4. One continuous part of the post OR of one comment. Never join two
   sentences, two comments, or a comment and the post.
5. When who_has_it is "nobody", evidence is "" (code rejects any quote then).
6. When no part of the text shows someone having the problem, do not invent
   one: who_has_it is "nobody" and problem is "none".

Example. Comment: "My weekly limit hit after 14h only. Anyone else?"
- good: "My weekly limit hit after 14h"
- bad: "The user unexpectedly exhausted their weekly allowance." (reworded)
- bad: "[2] My weekly limit hit after 14h" (comment number copied)
