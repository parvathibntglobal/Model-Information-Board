"""Run THREAD RADAR once: fetch, check, sort, write the review file.

    py -3.12 web/src/kitepulse/thread_radar/run.py
    py -3.12 web/src/kitepulse/thread_radar/run.py --only reddit
    py -3.12 web/src/kitepulse/thread_radar/run.py --only x --max-threads 5   # small X trial
    py -3.12 web/src/kitepulse/thread_radar/run.py --no-model          # Reddit fetch + check
                                                                       # only (X needs the model)
    py -3.12 web/src/kitepulse/thread_radar/run.py --resort var/thread-radar/<stamp>   # model only

Needs in .env: RAPIDAPI_KEY (Reddit, the board's shared quota), X_RAPIDAPI_KEY
(X), OPENROUTER_API_KEY and USER_AGENT (the model). Hosts are in
config/engine.yaml. A missing key skips that step and says so.

Output, one folder per run:  var/thread-radar/<UTC stamp>/
    review.json     every kept thread, best fit first (no review.md since 2026-11-24)
    model-picks.json  only the threads the model rated high or medium
    review.csv      the same list as review.json with an empty person_verdict column
    summary.json    limits, calls, counts, drop reasons, quota left, spend
    threads.jsonl   every thread seen: kept and dropped, with the model's answer
    run.log         every step, one line each
    events.jsonl    every step as JSON (prompts, answers, tokens, cost)
    raw/            every API response body as received
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[3]  # thread_radar -> kitepulse -> src -> web -> repo
sys.path.insert(0, str(HERE))

import engine  # noqa: E402
import x_flow  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--only", choices=("reddit", "x"), help="fetch one platform only")
    ap.add_argument("--max-threads", type=int,
                    help="lower the per-platform thread limit for this run (never raises it)")
    ap.add_argument("--no-model", action="store_true", help="skip the model step")
    ap.add_argument("--resort", type=Path, metavar="RUN_DIR",
                    help="no fetch: re-run the model step on an earlier run's kept threads")
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "var" / "thread-radar")
    args = ap.parse_args()

    try:
        from dotenv import load_dotenv
        load_dotenv(REPO_ROOT / ".env", override=False)
    except ImportError:
        pass

    cfg = engine.load_config()
    xc = x_flow.load_x_config(cfg)
    if args.max_threads is not None:
        reddit = cfg.engine["sources"]["reddit"]
        reddit["max_threads"] = min(reddit["max_threads"], args.max_threads)
        # X: the number of posts the model judges in the whole run
        xc.flow["max_candidates_per_run"] = min(xc.flow["max_candidates_per_run"],
                                                args.max_threads)

    now = datetime.now(UTC)
    out_dir = args.out / now.strftime("%Y%m%dT%H%M%SZ")
    log = engine.RunLog(out_dir)
    log.event("load", f"{len(cfg.problems)} problems, "
              f"{sum(len(p.phrases) for p in cfg.problems)} phrases, model "
              f"{cfg.engine['model']['name']}; output {out_dir}",
              engine_config=cfg.engine, problems=[asdict(p) for p in cfg.problems])

    import httpx
    http = httpx.Client(timeout=60)
    ua = (os.environ.get("USER_AGENT") or "").strip()
    kept, dropped, stats = [], [], {}
    x_model: dict = {"skipped": "X not fetched"}
    if args.resort:
        # Model step only, on the threads an earlier run kept. No fetch call.
        # split("\n"), not splitlines(): a tweet can hold U+2028, which
        # splitlines() treats as a line end, cutting a JSON line in two.
        for line in (args.resort / "threads.jsonl").read_text(encoding="utf-8").split("\n"):
            if not line.strip():
                continue
            row = json.loads(line)
            row["matched"] = [tuple(m) for m in row["matched"]]
            t = engine.Thread(**{**row, "model": None})
            (kept if t.status == "kept" else dropped).append(t)
        stats["resort"] = {"skipped": f"no fetch; {len(kept)} kept threads re-read from "
                                      f"{args.resort}"}
        log.event("fetch", stats["resort"]["skipped"])
    for name, src in cfg.engine["sources"].items():
        if args.resort:
            break
        if args.only and name != args.only:
            log.event("fetch", f"{name}: skipped (--only {args.only})")
            continue
        key = (os.environ.get(src["key_env"]) or "").strip()
        if not (key and ua):
            log.event("fetch", f"{name}: SKIPPED, {src['key_env']} or USER_AGENT not in .env")
            stats[name] = {"skipped": f"{src['key_env']} or USER_AGENT not in .env"}
            continue
        if name == "x":
            # X rates as it searches (x_flow.py), so with --no-model (no key
            # passed) it sends no search at all and every topic says why.
            k, d, s, x_model = x_flow.run_x(cfg, xc, http, log, key=key,
                                            host=src["rapidapi_host"], user_agent=ua, now=now,
                                            api_key="" if args.no_model else None)
            kept += k
            dropped += d
            stats[name] = s
            continue
        k, d, s = engine.fetch_platform(cfg, http, log, name, key=key,
                                        host=src["rapidapi_host"], user_agent=ua, now=now)
        kept += k
        dropped += d
        stats[name] = s.as_dict()

    # X threads were rated by x_flow already, except on --resort (an earlier
    # run's threads come back with no answer and are sorted the Reddit way).
    unsorted = [t for t in kept if t.model is None]
    if args.no_model:
        model = {"skipped": "--no-model"}
        for t in unsorted:
            t.model = {"state": "not_sorted", "why": "--no-model"}
        log.event("sort", "skipped (--no-model)")
    else:
        model = engine.sort_threads(cfg, unsorted, log, http)
    http.close()

    sources = {}
    for name, s in stats.items():
        if "skipped" in s:
            sources[name] = {"skipped": s["skipped"]}
            continue
        if name == "x":
            sources[name] = {
                "x_calls": s["api_calls"], "search_calls": s["calls"],
                "reply_calls": s["reply_calls"], "deeper_reads": s["deeper_reads"],
                "posts_read": s["posts_read"], "judged": s["kept"],
                "not_judged": s["dropped"], "comments_read_for": s["reply_threads"],
                "stopped_because": s["stopped_because"],
                "quota_left": s["quota_left"],
                # Every topic, the empty ones too: a topic with 0 is a finding.
                "topics": s["topics"],
            }
            continue
        src = cfg.engine["sources"][name]
        sources[name] = {
            "search_calls": s["calls"], "posts_read": s["posts_read"], "kept": s["kept"],
            "limit": src["max_threads"], "per_topic_limit": src["max_per_problem"],
            "stopped_because": s["stopped_because"],
            "searches_skipped_topic_full": s["skipped_searches"],
            "reply_calls": s["reply_calls"], "replies_read_for": s["reply_threads"],
            "quota_left": s["quota_left"],
            # Every topic, the empty ones too: a topic with 0 is a finding.
            "kept_per_topic": {p.key: s["per_problem"].get(p.key, 0) for p in cfg.problems},
        }
    spend = {"reddit_sort": model.get("usd"), "x_flow": x_model.get("usd")}
    run_info = {"run_at": now.isoformat(), "model": cfg.engine["model"]["name"],
                "model_spend_usd": spend, "sources": sources}
    engine.write_review(cfg, kept, out_dir, run_info)
    engine.write_threads(kept + dropped, out_dir)
    summary = {"run_at": now.isoformat(), "sources": stats, "model": model, "x_model": x_model,
               "kept": len(kept), "dropped": len(dropped), "out_dir": str(out_dir)}
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, default=str),
                                          encoding="utf-8")
    log.event("write", f"review.json: {len(kept)} threads to check; model-picks.json: the "
              f"high and medium ones; threads.jsonl: {len(kept) + len(dropped)} seen",
              summary=summary)
    log.close()
    print(f"\nReview files: {out_dir / 'review.json'}\n              "
          f"{out_dir / 'model-picks.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
