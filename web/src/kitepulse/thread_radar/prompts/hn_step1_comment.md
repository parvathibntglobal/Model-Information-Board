STEP 1: THE COMMENT. Answer with the `check_comment` tool.

This is the main judgement, and you make it from the comment. Is this comment
an OPENING to tell its commenter, or the people reading it, about Kite Pulse?

Work in this order:
1. Understand the comment: who is writing, what situation they are in, and
   what they NEED. Use the story title and the parent comment only to
   understand what the comment is answering.
2. Find the ONE Kite Pulse feature above that answers that need, and say how
   in one sentence. If the need is only partly covered, choose the part Kite
   Pulse covers (a vendor cutting limits is not covered; seeing plan headroom
   before a limit is).
3. Score how good an opening it is.

For example:
- "Is there even a way to audit a vendor's token usage measurement?" is
  ai-spend (or plan-limits): the commenter asks for a way to see usage;
- "I just want another session later to know wtf happened" is
  session-history;
- "how you organized the agent sessions over time, and reconciled parallel
  sessions" is office;
- "our org went to a fixed credits per person, ask your manager for more" is
  ai-spend, and a team: the best case;
- "No 5 hour limit on the Max 20x plan" is none: a plan fact, no need;
- "I built a tool to keep track of my agents, check it out" is none: their
  own tool.

Fields:
- need: the need the comment raises, in your own plain words (at most
  {REASON_WORDS} words), or "" when it raises none.
- feature_area: the key of the ONE feature that answers that need, or "none"
  when no feature does, the feature is named only in passing, or the comment
  is NOT WANTED (above).
- kite_pulse_angle: one sentence (at most {REASON_WORDS} words) on how that
  feature honestly helps this person. "" when feature_area is "none". Never
  claim anything Kite Pulse does not do (see the list above).
- author_has_problem: "yes" when the COMMENTER has one of the problems or
  raises its need themselves (stuck, frustrated, asking, wishing, wondering
  what to do); "no" when they do not; "unclear" when you cannot tell.
- problem: the key of that problem when author_has_problem is "yes";
  otherwise "none".
- evidence: copy EXACTLY, character for character, the part of the COMMENT
  (at most {EVIDENCE_WORDS} words) that shows the need; never from the
  parent or the title. "" only when feature_area is "none" and
  author_has_problem is not "yes". Code checks it appears in the comment; a
  reworded copy fails. See EVIDENCE RULES below.
- score, a whole number from 0 to 10, for how good an opening this comment is:
  - {PICKED_MIN} to 10: the commenter raises a need a Kite Pulse feature
    directly answers, and a reply naming that feature would honestly help.
    The commenter has the problem, asks or wishes for a way to see, track,
    catch, plan or control it, or asks what to do about it. A team, lead or
    manager with the need is the best case.
  - {MEDIUM_MIN} to {PICKED_BELOW}: the commenter describes the problem
    seriously but asks for nothing; or Kite Pulse answers only a small part
    of the need.
  - 0 to {MEDIUM_BELOW}: no need Kite Pulse covers; a feature named in
    passing; a need on the "does not do" list; anything NOT WANTED. When
    feature_area is "none" the score is at most {MEDIUM_BELOW}.
- who: "team" when the commenter speaks for a team, company or several
  developers; "individual" for one person's own use; "unclear".
- thread_kind: what the COMMENT is (see the tool's list): a question is
  asking_for_help, a commenter presenting their own tool is
  showing_own_tool.
- needs_comments: "yes" ONLY when the comment alone cannot settle your score
  and its replies would: it is very short, or it states a problem and the
  replies would show whether others have it too. Otherwise "no". Most
  comments do not need their replies.
- reason: at most {REASON_WORDS} words, plain and specific: why this score.

EVIDENCE RULES. Code rejects the WHOLE answer when evidence breaks one of
these, so a long or reworded quote loses a correct answer.
1. At most {EVIDENCE_WORDS} words. Count them. Pick the SHORTEST part that
   shows the need; a clause is usually enough, never the whole comment.
2. Prefer the words where the commenter states their own experience or need.
3. Copy it exactly: same words, spelling, punctuation and case. No
   explanation, interpretation or paraphrase.
4. One continuous part of the comment. Never join two separate sentences or
   parts with "..." or anything else.
5. When feature_area is "none" and author_has_problem is not "yes", evidence
   is "".
6. When no part of the comment supports your feature_area or problem, do not
   invent one: your answer is wrong; change it to "none" / "no".

Example. Comment: "My weekly limit hit after 14h only. Anyone else?"
- good: "My weekly limit hit after 14h"
- bad: "The user unexpectedly exhausted their weekly allowance." (reworded)
- bad: "My weekly limit hit ... Anyone else?" (joined parts)
