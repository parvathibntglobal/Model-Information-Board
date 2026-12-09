"""Try ONE X search for ONE phrase and print what came back, post by post.

    py -3.12 web/src/kitepulse/thread_radar/try_one_phrase.py "hit my weekly limit"
    py -3.12 web/src/kitepulse/thread_radar/try_one_phrase.py "hit my weekly limit" --posts 5
    py -3.12 web/src/kitepulse/thread_radar/try_one_phrase.py "hit my weekly limit" --no-model
    py -3.12 web/src/kitepulse/thread_radar/try_one_phrase.py --topic plan-limits --no-model
    py -3.12 web/src/kitepulse/thread_radar/try_one_phrase.py --topic plan-limits \
        --extra "hit my limit" --extra "running out of tokens" --no-model

A manual probe, not part of the run. It uses the same code as run.py's X flow
(x_flow.py): the same query, the same two model steps and prompts, the same
checks in code. The only differences: one search, no topic limits, and the
first `--posts` posts are judged.

For each post it prints the post as the API returned it, then step 1 (the
model reading the post: the need, the Kite Pulse feature and angle, a score),
and, only when step 1 asks for comments, the comments read and step 2 (the
model reading post + comments). Code sets the fit from the last valid score.

Calls: 1 X search, at most 1 X comments call per post that passes step 1, and
at most 2 model calls per post (3 if more comments are read).

Output: var/thread-radar-try/<UTC stamp>/
    raw/          every API response body exactly as received (search, comments)
    run.log       every step, one line each
    events.jsonl  every step as JSON, including each model prompt and answer
    result.json   each post with its step 1 and step 2 answers
var/thread-radar-try/report.txt (with --topic): rebuilt after every --topic
    run, one section per topic tried in that folder (the newest run of each),
    by phrase_report.py.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import textwrap
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE))

import engine  # noqa: E402
import x_flow  # noqa: E402

LINE = "=" * 78


def _wrap(text: str, indent: str = "    ") -> str:
    return "\n".join(textwrap.fill(p, 74, initial_indent=indent, subsequent_indent=indent)
                     or indent for p in (text or "").split("\n"))


def _show_answer(title: str, ans: dict) -> None:
    print(f"\n  -- {title}: {ans.get('state')}"
          + (f"  (tokens {ans.get('input_tokens')}/{ans.get('output_tokens')}, "
             f"${ans.get('usd')})" if "usd" in ans else ""))
    if ans.get("why"):
        print(f"     why: {ans['why']}")
    for k, v in (ans.get("arguments") or {}).items():
        print(f"     {k}: {json.dumps(v, ensure_ascii=False)}")
    if ans.get("check_failures"):
        print(f"     CODE CHECK FAILED: {ans['check_failures']}")
    if ans.get("note"):
        print(f"     note: {ans['note']}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("phrase", nargs="?",
                    help="the phrase to search, e.g. \"weekly limit\" (or use --topic)")
    ap.add_argument("--topic", metavar="KEY",
                    help="ONE search for a whole topic: all its phrases joined by OR, "
                         "e.g. --topic plan-limits")
    ap.add_argument("--extra", action="append", default=[], metavar="PHRASE",
                    help="with --topic: add a phrase for this test only (repeatable), "
                         "e.g. --extra \"hit my limit\"")
    ap.add_argument("--posts", type=int, default=3, help="posts to show and judge (default 3)")
    ap.add_argument("--no-model", action="store_true", help="search only, no model call")
    ap.add_argument("--unquoted", action="store_true",
                    help="search the phrase WITHOUT quotes (each word anywhere), to compare")
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "var" / "thread-radar-try")
    args = ap.parse_args()

    try:
        from dotenv import load_dotenv
        load_dotenv(REPO_ROOT / ".env", override=False)
    except ImportError:
        pass

    cfg = engine.load_config()
    xc = x_flow.load_x_config(cfg)
    src = cfg.engine["sources"]["x"]
    x_key = (os.environ.get(src["key_env"]) or "").strip()
    ua = (os.environ.get("USER_AGENT") or "").strip()
    if not (x_key and ua):
        print(f"{src['key_env']} or USER_AGENT is not in .env")
        return 1

    # The phrase's own topic (matched with or without its quotes), for its
    # needs_context, and the phrase as x_keywords.yaml writes it; a phrase in
    # no topic is searched as typed, with the context words.
    def bare(p: str) -> str:
        return p.strip().strip('"').lower()
    if bool(args.phrase) == bool(args.topic):
        ap.error("give a phrase or --topic KEY, not both and not neither")
    if args.topic:
        # --topic: every phrase of the topic in ONE query, "(p1 OR p2 ...)".
        topic = next((t for t in xc.topics if t.key == args.topic), None)
        if topic is None:
            ap.error(f"no topic {args.topic!r}; topics: {[t.key for t in xc.topics]}")
        phrases = list(topic.phrases) + [f'"{bare(p)}"' for p in args.extra]
        if args.unquoted:
            phrases = [bare(p) for p in phrases]
        phrase = " OR ".join(phrases)
    else:
        phrase, topic = args.phrase, None
        for t in xc.topics:
            for p in t.phrases:
                if bare(p) == bare(args.phrase):
                    phrase, topic = p, t
        if args.unquoted:
            phrase = bare(phrase)
        phrases = [phrase]
    topic = replace(topic, phrases=(phrase,)) if topic else \
        x_flow.XTopic("(not in x_keywords.yaml)", True, (phrase,))

    def matched(text: str) -> list[str]:
        """The searched phrases that appear in the text, compared on words
        only as X does ("5-hour limit" matches "5 hour limit")."""
        from phrase_report import words
        flat = f" {words(text)} "
        return [bare(p) for p in phrases if f" {words(p)} " in flat]
    # Step 2 may read more comments; never more than 3 extra pages in this probe.
    xc.flow["max_api_calls_per_run"] = 1 + 3 * args.posts

    import httpx
    now = datetime.now(UTC)
    out = args.out / now.strftime("%Y%m%dT%H%M%SZ")
    log = engine.RunLog(out, echo=False)
    http = httpx.Client(timeout=60)
    api_key = "" if args.no_model else (os.environ.get("OPENROUTER_API_KEY") or "")
    run = x_flow.XRun(cfg, xc, http, log, x_key, src["rapidapi_host"], ua, now,
                      api_key.strip(), __import__("time").sleep)
    run.systems = {s: x_flow.system_prompt(cfg, xc, s) for s in ("post", "conversation")}
    if not run.api_key:
        run._stop_model("--no-model" if args.no_model else "OPENROUTER_API_KEY not set")

    query = x_flow.phrase_query(cfg, xc, topic, phrase, now)
    print(LINE)
    print(f"PHRASE : {phrase}   (topic: {topic.key})")
    print(f"QUERY  : {query}   ({len(query)} chars)")
    print(f"TYPE   : {xc.flow['search_type']}   model: {cfg.engine['model']['name']}")
    print(LINE)

    payload = run.search(query, None)
    if payload is None:
        print(f"Search failed; see {out / 'run.log'}")
        return 1
    posts, _ = engine.x_threads(payload, f"{topic.key}: {phrase}")
    print(f"API returned {len(posts)} posts (quota left {run.stats.quota_left}); "
          f"judging the first {args.posts} the prefilter keeps.")
    print(f"Raw response: {out / 'raw'}")
    # Over EVERY returned post, not only those shown: which phrase brought it.
    per = {bare(p): 0 for p in phrases}
    none = 0
    for t in posts:
        hits = matched(t.text)
        none += not hits
        for h in hits:
            per[h] += 1
    print(f"\nPhrase as written, over all {len(posts)} returned posts:")
    for p, n in per.items():
        print(f"  {n:3}  {p}")
    print(f"  {none:3}  (none of the phrases as written)")

    # The same prefilter as run.py's X flow, before any model call: bait, near
    # copies and an author's posts past the cap are listed, never judged, and
    # take none of the --posts slots.
    import prefilter
    pre = prefilter.Prefilter(prefilter.load(xc.flow))
    to_judge = []
    for t in posts:
        hit = pre.copy_or_bait(t) or (None if len(to_judge) >= args.posts
                                      else pre.author_full(t))
        if hit:
            t.status, t.drop_reason = "dropped", hit[1]
        elif len(to_judge) < args.posts:
            to_judge.append(t)
            pre.judged(t)
    filtered = [t for t in posts if t.drop_reason]
    if filtered:
        print(f"\nPrefilter dropped {len(filtered)} post(s) before the model:")
        for t in filtered:
            print(f"  {t.url}\n    {t.drop_reason}")

    results = []
    for i, t in enumerate(to_judge, 1):
        print(f"\n{LINE}\nPOST {i}  {t.url}")
        print(f"  by {t.place}  at {t.created}  comments (X says): {t.comments}")
        print(_wrap(t.text))
        hits = matched(t.text)
        print(f"  phrase in the post as written: {', '.join(hits) if hits else 'NONE'}")
        if run.model["stopped_because"]:
            print(f"\n  -- model not called: {run.model['stopped_because']}")
        else:
            x_flow.evaluate(run, t)
            m = t.model or {}
            pc = m.get("post_check")
            if pc:   # step 2 ran or step 1 stopped it with a fit: show step 1 first
                _show_answer("STEP 1 (post only)", {"state": pc.get("state"), "arguments": {
                    k: v for k, v in pc.items() if k not in ("state", "check_failures")},
                    "check_failures": pc.get("check_failures")})
            if m.get("stage") == "conversation":
                if t.replies:
                    print(f"\n  -- COMMENTS READ ({len(t.replies)}):")
                    for j, r in enumerate(x_flow.shown(xc, t), 1):
                        print(_wrap(f"[{j}] {r}", "     "))
                else:
                    print("\n  -- COMMENTS READ: none")
                _show_answer("STEP 2 (post + comments)", m)
            elif not pc:
                _show_answer("STEP 1 (post only)", m)
            else:
                if m.get("conversation_check"):
                    print(f"\n  -- STEP 2 failed: {m['conversation_check']}")
                print(f"     note: {m.get('note')}")
            step = "step 2" if m.get("stage") == "conversation" else "step 1"
            print(f"\n  => FIT (set by code from the {step} score): {m.get('fit', '-')}")
        results.append(asdict(t))
    # The posts not judged too (model None): past --posts, or dropped by the
    # prefilter (with drop_reason), so phrase_report.py counts every post the
    # search returned.
    chosen = {t.id for t in to_judge}
    results += [asdict(t) for t in posts if t.id not in chosen]

    http.close()
    (out / "result.json").write_text(json.dumps(
        {"topic": topic.key, "phrase": phrase, "query": query, "posts_returned": len(posts),
         "phrase_counts": per, "posts_with_no_phrase": none,
         "model": run.model, "posts": results}, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8")
    log.close()
    print(f"\n{LINE}\nX calls: {run.api_calls}   model calls: {run.model['calls']} "
          f"(valid {run.model['valid']}, invalid {run.model['invalid']}, "
          f"failed {run.model['failed']})   spend: ${run.model['usd']}")
    print(f"Files: {out}")
    if args.topic:
        # One report for every topic tried in this --out folder, rebuilt now.
        import phrase_report
        report = args.out / "report.txt"
        used = phrase_report.write_topic_report(args.out, report)
        print(f"Report ({len(used)} topics, newest run of each): {report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
