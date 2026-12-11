"""Run the HACKER NEWS search (hn.py, config/hn.yaml) and the model step
that orders its comments (hn_model.py, hn.yaml `model:`).

    py -3.12 web/src/kitepulse/thread_radar/try_hn.py
    py -3.12 web/src/kitepulse/thread_radar/try_hn.py --max-judged 5   # a sample
    py -3.12 web/src/kitepulse/thread_radar/try_hn.py --no-model       # fetch only

Calls: one Algolia search per query in hn.yaml, then one call per comment tree
read (at most max_tree_reads). Free, no key; USER_AGENT from .env. Then one
model call per judged comment, a second only when step 1 asks for the
replies; OPENROUTER_API_KEY from .env, capped by hn.yaml model_budget_usd.

Output: var/thread-radar-hn/<UTC stamp>/
    raw/          every API response body exactly as received
    run.log       every step, one line each
    events.jsonl  every step as JSON, every model prompt and answer included
    result.json   stories best-rated first, each with its candidate comments
                  (link, text, parent, replies, the queries that found it,
                  the model's answer); launches under `research`; hiring
                  threads under `skipped`
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import textwrap
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE))

import engine  # noqa: E402
import hn  # noqa: E402
import hn_model  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--max-trees", type=int,
                    help="lower hn.yaml max_tree_reads for this run (never raises it)")
    ap.add_argument("--max-judged", type=int,
                    help="lower hn.yaml model.max_judged_per_run for this run (never raises it)")
    ap.add_argument("--no-model", action="store_true", help="fetch only; nothing is rated")
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "var" / "thread-radar-hn")
    args = ap.parse_args()
    try:
        from dotenv import load_dotenv
        load_dotenv(REPO_ROOT / ".env", override=False)
    except ImportError:
        pass
    ua = (os.environ.get("USER_AGENT") or "").strip()
    if not ua:
        print("USER_AGENT is not in .env")
        return 1
    cfg = hn.load()
    if args.max_trees is not None:
        cfg["max_tree_reads"] = min(cfg["max_tree_reads"], args.max_trees)
    mc = hn_model.load_model()
    if args.max_judged is not None:
        mc["max_judged_per_run"] = max(1, min(mc["max_judged_per_run"], args.max_judged))
    ecfg = engine.load_config()

    import httpx
    now = datetime.now(UTC)
    out = args.out / now.strftime("%Y%m%dT%H%M%SZ")
    log = engine.RunLog(out, echo=False)
    with httpx.Client(timeout=60) as http:
        api = hn.Api(http, log, ua, cfg["min_interval_seconds"])
        result = hn.collect(cfg, api, log, now)
        key = "" if args.no_model else (os.environ.get("OPENROUTER_API_KEY") or "")
        model = hn_model.judge_all(ecfg, mc, result, http, log, key, ua,
                                   off="--no-model" if args.no_model else None)
    log.close()
    (out / "result.json").write_text(json.dumps(
        {"run_at": now.isoformat(), **result}, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8")

    for s in result["stories"]:
        print(f"\n{s['url']}  {s['comments']} comments, {s['points']} points\n  {s['title']}")
        for c in s["candidates"][:4]:
            m = c.get("model") or {}
            rated = f"{m['fit']} {m['score']}" if m.get("fit") else "not rated"
            print(textwrap.shorten(f"  - [{rated}] {c['url']} {c['text']}", 160))
            if m.get("fit") in ("high", "medium"):
                ch = (m.get("replies_check") if m.get("fit_from") == "step 2"
                      else m.get("comment_check")) or {}
                print(textwrap.shorten(f"      why: {ch.get('reason')}", 160))
        if len(s["candidates"]) > 4:
            print(f"  ... {len(s['candidates']) - 4} more")
    print("\nRESEARCH (launches, not reply targets):")
    for s in result["research"]:
        print(f"  {s['comments']} comments  {s['url']}  {s['title']}")
    print("\nPER QUERY (returned / Algolia nbHits)")
    for q in result["queries"]:
        print(f"  {q['returned']:3} / {q['nb_hits']}  {q['kind']:7} {q['query']}"
              + ("  FAILED" if q["failed"] else ""))
    print(f"\n{result['counts']}\nAPI calls {result['api_calls']}, errors {result['api_errors']}"
          f"\nMODEL: {model['judged']} judged in {model['calls']} calls "
          f"({model['step2_calls']} with replies), ${model['usd']} of ${model['budget_usd']}; "
          f"high {model['high']}, medium {model['medium']}, low {model['low']}, "
          f"not rated {model['not_rated']}. Stopped: {model['stopped_because']}"
          f"\nFiles: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
