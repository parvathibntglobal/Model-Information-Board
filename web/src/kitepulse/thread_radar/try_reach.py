"""Run the HIGH-REACH X search (reach.py, config/x_reach.yaml) and print every post.

    py -3.12 web/src/kitepulse/thread_radar/try_reach.py
    py -3.12 web/src/kitepulse/thread_radar/try_reach.py --no-model
    py -3.12 web/src/kitepulse/thread_radar/try_reach.py --limit 20
    py -3.12 web/src/kitepulse/thread_radar/try_reach.py --phrase '"software factory"' \
        --min-faves 500

A manual run, separate from the complaint search (try_one_phrase.py), which
it does not change:
    1. ONE Top search per phrase, with min_faves/min_replies, over
       max_thread_age_days; a phrase in run.second_page gets one more page.
    2. A post found by several phrases is kept once, with every phrase.
    3. prefilter.py drops bait and near copies, as in the complaint search.
    4. EVERY post left is judged, most replies first, by reach.judge: step 1
       on the post; comments + step 2 only when step 1 names a feature or a
       problem. The fit is the better of the two, set by code.
    The run stops at run.max_x_calls or run.model_budget_usd (x_reach.yaml);
    posts not reached are kept in the output and say why.

Output: var/thread-radar-reach/<UTC stamp>/
    raw/          every API response body exactly as received
    run.log       every step, one line each
    events.jsonl  every step as JSON, including each model prompt and answer
    result.json   every post, best fit first, then most replies, then likes:
                  text, engagement, phrases, comments, both answers, the fit;
                  and per-phrase yield (returned, judged, high, medium)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import textwrap
import time
from collections import defaultdict
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE))

import engine  # noqa: E402
import prefilter  # noqa: E402
import reach  # noqa: E402
import x_flow  # noqa: E402

LINE = "=" * 78


def _wrap(text: str, indent: str = "    ") -> str:
    return "\n".join(textwrap.fill(p, 74, initial_indent=indent, subsequent_indent=indent)
                     or indent for p in (text or "").split("\n"))


def _n(v) -> str:
    return "?" if v is None else f"{v:,}"


def _args(ans: dict | None) -> dict:
    return ((ans or {}).get("arguments") or {}) if (ans or {}).get("state") == "valid" else {}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--limit", type=int,
                    help="judge at most this many posts in all (most replies first); "
                         "without it, every post the prefilter keeps")
    ap.add_argument("--phrase", action="append", default=[], metavar="PHRASE",
                    help="search this phrase instead of x_reach.yaml's (repeatable)")
    ap.add_argument("--min-faves", type=int, help="override x_reach.yaml min_faves for this test")
    ap.add_argument("--min-replies", type=int,
                    help="override x_reach.yaml min_replies for this test")
    ap.add_argument("--no-model", action="store_true",
                    help="search only: no comments read, no model call")
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "var" / "thread-radar-reach")
    args = ap.parse_args()

    try:
        from dotenv import load_dotenv
        load_dotenv(REPO_ROOT / ".env", override=False)
    except ImportError:
        pass

    cfg = engine.load_config()
    xc = x_flow.load_x_config(cfg)
    rc = reach.load()
    limits = reach.load_run()
    if args.min_faves is not None:
        rc = replace(rc, min_faves=args.min_faves)
    if args.min_replies is not None:
        rc = replace(rc, min_replies=args.min_replies)
    phrases = tuple(args.phrase) or rc.phrases

    src = cfg.engine["sources"]["x"]
    x_key = (os.environ.get(src["key_env"]) or "").strip()
    ua = (os.environ.get("USER_AGENT") or "").strip()
    if not (x_key and ua):
        print(f"{src['key_env']} or USER_AGENT is not in .env")
        return 1

    import httpx
    now = datetime.now(UTC)
    out = args.out / now.strftime("%Y%m%dT%H%M%SZ")
    log = engine.RunLog(out, echo=False)
    xc.flow["max_api_calls_per_run"] = limits["max_x_calls"]
    xc.flow["model_budget_usd"] = limits["model_budget_usd"]
    api_key = "" if args.no_model else (os.environ.get("OPENROUTER_API_KEY") or "")
    run = x_flow.XRun(cfg, xc, httpx.Client(timeout=60), log, x_key, src["rapidapi_host"], ua,
                      now, api_key.strip(), time.sleep)
    run.systems = {s: x_flow.system_prompt(cfg, xc, s) for s in ("post", "conversation")}
    if not run.api_key:
        run._stop_model("--no-model" if args.no_model else "OPENROUTER_API_KEY not set")
    pre = prefilter.Prefilter(prefilter.load(xc.flow))
    since = x_flow._since(cfg, now)

    # 1-2. search every phrase; keep each post once, with every phrase that found it
    posts: dict[str, engine.Thread] = {}
    eng: dict[str, dict] = {}
    found: dict[str, list[str]] = defaultdict(list)
    yield_: dict[str, dict[str, int]] = {}
    for phrase in phrases:
        yield_[phrase] = {"returned": 0, "new": 0, "judged": 0, "high": 0, "medium": 0}
        q = reach.query(rc, (phrase,), xc.flow["query_suffix"], since)
        pages = 2 if phrase in limits["second_page"] else 1
        cursor = None
        for page in range(1, pages + 1):
            payload = run.search(q, cursor)
            if payload is None:
                print(f"SEARCH FAILED or cap reached: {q}  ({run.stop_all or 'see run.log'})")
                break
            got, cursor = engine.x_threads(payload, f"reach: {phrase}")
            eng.update(reach.engagement(payload))
            yield_[phrase]["returned"] += len(got)
            for t in got:
                found[t.id].append(phrase)
                if t.id not in posts:
                    posts[t.id] = t
                    yield_[phrase]["new"] += 1
            print(f"{len(got):3} posts (page {page})  {q[:110]}")
            if not (cursor and got):
                break

    # 3. prefilter, in the order X returned them
    kept: list[engine.Thread] = []
    for t in posts.values():
        hit = pre.copy_or_bait(t)
        if hit:
            t.status, t.drop_reason = "dropped", hit[1]
        else:
            kept.append(t)

    # 4. judge, most replies first
    kept.sort(key=lambda t: -((eng.get(t.id) or {}).get("replies") or 0))
    print(f"\n{len(posts)} posts after de-duplication, {len(kept)} after the prefilter; "
          f"judging {'all' if args.limit is None else f'at most {args.limit}'}, "
          f"most replies first. X calls so far: {run.api_calls}\n")
    judged = 0
    for t in kept:
        if args.limit is not None and judged >= args.limit:
            t.drop_reason = f"not judged: past --limit {args.limit}"
            continue
        if run.stop_all:
            t.drop_reason = f"not judged: {run.stop_all}"
            continue
        judged += 1
        e = eng.get(t.id, {})
        fit = reach.judge(run, xc, t, rc.comments_per_post)
        m = t.model or {}
        a1, a2 = _args(m.get("post_check")), _args(m.get("conversation_check"))
        for p in found[t.id]:
            yield_[p]["judged"] += 1
            if fit in ("high", "medium"):
                yield_[p][fit] += 1
        print(f"{LINE}\n[{judged}] {fit or '-':6} {t.url}  {_n(e.get('likes'))} likes, "
              f"{_n(e.get('replies'))} replies\n{_wrap(t.text[:400])}")
        if a1:
            angle = _wrap("angle: " + a1.get("kite_pulse_angle", ""))
            print(f"  step 1: score {a1.get('score')}  feature {a1.get('feature_area')}  "
                  f"problem {a1.get('problem')}\n{angle}")
        if a2:
            print(f"  step 2: score {a2.get('score')}  problem {a2.get('problem')}  "
                  f"who {a2.get('who_has_it')}  ({len(t.replies or [])} comments)")
        if m.get("note"):
            print(f"  note: {m['note']}")

    run.http.close()
    log.close()

    rank = reach.FIT_RANK
    rows = []
    for t in posts.values():
        e = eng.get(t.id, {})
        fit = (t.model or {}).get("fit")
        rows.append({**asdict(t), "found_by_all": found[t.id], "engagement": e, "fit": fit})
    rows.sort(key=lambda r: (rank.get(r["fit"], 3), -(r["engagement"].get("replies") or 0),
                             -(r["engagement"].get("likes") or 0)))
    (out / "result.json").write_text(json.dumps(
        {"phrases": phrases, "second_page": limits["second_page"], "min_faves": rc.min_faves,
         "min_replies": rc.min_replies, "x_calls": run.api_calls, "model": run.model,
         "posts_unique": len(posts), "after_prefilter": len(kept), "judged": judged,
         "phrase_yield": yield_, "posts": rows},
        indent=2, ensure_ascii=False, default=str), encoding="utf-8")

    print(f"\n{LINE}\nPER PHRASE  (returned / new to this run / judged / high / medium)")
    for p, y in yield_.items():
        print(f"  {y['returned']:3} {y['new']:3} {y['judged']:3} {y['high']:3} {y['medium']:3}  "
              f"{p[:80]}")
    print("\nBEST FIRST")
    for r in rows:
        if r["fit"] in ("high", "medium"):
            m = r["model"] or {}
            a1 = _args(m.get("post_check"))
            print(f"  {r['fit']:6} {_n(r['engagement'].get('replies')):>6} replies  "
                  f"{a1.get('feature_area', '-'):16} {r['url']}")
    print(f"\nposts {len(posts)}, after prefilter {len(kept)}, judged {judged}")
    print(f"X calls: {run.api_calls}   model calls: {run.model['calls']} "
          f"(valid {run.model['valid']}, invalid {run.model['invalid']}, "
          f"failed {run.model['failed']})   spend: ${run.model['usd']}")
    if run.stop_all:
        print(f"STOPPED: {run.stop_all}")
    print(f"Files: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
