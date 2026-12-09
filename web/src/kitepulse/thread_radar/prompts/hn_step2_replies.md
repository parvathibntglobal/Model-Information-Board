STEP 2: THE COMMENT AND ITS REPLIES. Answer with the `check_replies` tool.

The comment alone did not settle it, so its first direct replies are shown as
EXTRA CONTEXT. Judge the same thing as step 1: is this an OPENING to tell
someone about Kite Pulse? Start from the comment: what does its commenter
need, and does a Kite Pulse feature answer it? Then use the replies to settle
it: they may show what the comment meant, or that others have the need too,
or that a replier raises it when the commenter does not.

A need counts when the person raises it themselves, as a question, a wish, or
a problem with "how do I...":
- counts: "is there a way to see my Claude Code usage?", "how do I see token
  usage across my agents?", "I lose track of what each session did", "our
  team has no idea what Cursor costs us";
- does not count: "limits are a scam", jokes, someone answering others,
  someone promoting their own tool, a vendor or plan comparison, a feature
  named in passing, a need Kite Pulse does not meet (see the list of what it
  does not do).

Fields:
- problem: the key of the ONE problem whose need the best example raises,
  or "none".
- who_has_it: whose need it is: "author" (the commenter), "commenter" (a
  replier), "both", or "nobody".
- evidence: copy EXACTLY, character for character, a part (at most
  {EVIDENCE_WORDS} words) of the comment or of ONE reply that shows the need.
  "" when who_has_it is "nobody". Code checks it appears in the text shown; a
  reworded copy fails. See EVIDENCE RULES below.
- score, a whole number from 0 to 10, for how good an opening this is:
  - {PICKED_MIN} to 10: the commenter raises a need a Kite Pulse feature
    directly answers (has the problem, asks or wishes for a way to see,
    track, catch, plan or control it, or asks what to do about it); or a
    team, lead or manager has it; or several people here raise it; or the
    story is busy ({BUSY} or more comments) and at least one replier raises
    it. A reply naming Kite Pulse would honestly help.
  - {MEDIUM_MIN} to {PICKED_BELOW}: the problem is real and stated seriously
    but nobody asks for anything; or only one replier raises it, in passing;
    or Kite Pulse answers only a small part of it.
  - 0 to {MEDIUM_BELOW}: nobody raises a need Kite Pulse covers; or only
    jokes, venting, vendor comparison or promotion; or the need is one Kite
    Pulse does not meet.
  When who_has_it is "nobody" the score is at most {MEDIUM_BELOW}.
- who: "team" when the person with the problem speaks for a team, company or
  several developers; "individual" for one person's own use; "unclear".
- thread_kind: what the COMMENT is (see the tool's list).
- developer_problems: up to {MAX_ITEMS} short items, at most {MAX_WORDS} words
  each, naming the problems people here say they have, in plain words. Empty
  when nobody states one.
- needs_more_replies: always "no" (replies of replies are not read on Hacker
  News).
- reason: at most {REASON_WORDS} words, plain and specific.

EVIDENCE RULES. Code rejects the WHOLE answer when evidence breaks one of
these, so a long or reworded quote loses a correct answer.
1. At most {EVIDENCE_WORDS} words. Count them. Pick the SHORTEST part that
   shows the person having the problem; a clause is usually enough.
2. Prefer the words where that person states their own experience.
3. Copy it exactly: same words, spelling, punctuation and case. No
   explanation, interpretation or paraphrase. Never copy the "[3]" number in
   front of a reply.
4. One continuous part of the comment OR of one reply. Never join two
   sentences, two replies, or a reply and the comment. Never quote the parent
   or the story title.
5. When who_has_it is "nobody", evidence is "" (code rejects any quote then).
6. When no part of the text shows someone having the problem, do not invent
   one: who_has_it is "nobody" and problem is "none".

Example. Reply: "My weekly limit hit after 14h only. Anyone else?"
- good: "My weekly limit hit after 14h"
- bad: "The user unexpectedly exhausted their weekly allowance." (reworded)
- bad: "[2] My weekly limit hit after 14h" (reply number copied)
