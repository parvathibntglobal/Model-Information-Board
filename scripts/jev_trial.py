"""A trial, not a pipeline stage: ask TypeSafe Jev about the feed posts a person judged.

    python scripts/jev_trial.py run   [--limit N]     # one Jev call per organic post
    python scripts/jev_trial.py report <run_dir>      # compare its answers with the verdicts

WHAT IT MEASURES. Three questions per post, frozen in QUESTIONS below and written
with a sha256 into the run folder before the first call, so a later edit cannot
pass for the questions this run asked:

    useful  noul    would a reader want it? compared with anooj's useful / not_useful
    tier    choice  the feed's tiers by MEANING, compared with code's tiers by TERMS
    kind    choice  the 9 types of the AI Watch stage-7 plan (#feat/iai-watch-quality-
                    filters); no hand labels exist for it, so it is only cross-tabbed

The criteria were written from anooj's rulings (contract/browser_feeds.yaml,
2026-12-09), not from the verdicts. A run that changes them after reading these
results is IN SAMPLE and must be reported as such.

WHAT IT SENDS. The post's text, author handle, platform, subreddit and a media
count. Never the verdict or its note (that would be the label). Pictures are not
sent.

WHAT IT KEEPS. Every request and response, one line per post, in
~/.mib-feeds/experiments/ (outside any repo: it holds post text). A failed call is
recorded as failed with no answer, never as "not useful" (rule 6). Each line
carries OpenRouter's reported cost; nothing is written to spend_ledger, because
this is a trial run by hand on the board's key, and its total is printed.

Rule 2: nothing here changes a tier, a page or a stored post. It is a measurement.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import httpx

MODEL = "typesafe/jev-1.14"
ENDPOINT = "https://openrouter.ai/api/alpha/decisions"
DATA = Path("C:/Users/anooj/.mib-feeds")
ENV = Path("C:/Users/anooj/Model-Information-Board/.env")
THRESHOLD = 0.5  # fixed before the run: noul >= 0.5 reads as "useful"
JEV_AI = ("tier_1", "tier_2", "tier_3")  # Jev's answers that say "about AI"
CODE_AI = ("1", "2", "3")  # code's tiers that say "about AI"

QUESTIONS = {
    "useful": {
        "type": "noul",
        "instructions": (
            "Would a reader who follows how AI is really used and built want to read this "
            "post? Judge `text`, written by `author` on `platform`."
        ),
        "criteria": {
            "true": (
                "Substantive and specific: a real use case or first-hand experience with AI, "
                "a research result, a tool someone can use, practical tips or a how-to, "
                "measured results or figures, or a reasoned view with detail. An account "
                "reporting other models' benchmark scores counts."
            ),
            "false": (
                "Thin or not worth reading: vague hype or generic AI talk, very short with "
                "nothing specific, a company or tool promoting its own product, selling or "
                "money-making pitches, job seeking or hiring posts, ads, jokes or memes, or "
                "not about AI."
            ),
        },
    },
    "tier": {
        "type": "choice",
        "instructions": "Which of these best describes the post in `text`?",
        "criteria": {
            "tier_1": (
                "Connects AI with a specific industry or line of work (for example medicine, "
                "law, finance, retail, education, manufacturing, marketing, design, software "
                "teams) AND is a real use case, practical tips or a how-to, a tool, or research."
            ),
            "tier_2": (
                "Connects AI with a specific industry or line of work, but as news, opinion, a "
                "question, a discussion or market talk, not as a use case, tips, a tool or "
                "research."
            ),
            "tier_3": (
                "About AI (models, agents, AI tools, machine learning, automation with AI) but "
                "names no specific industry or line of work."
            ),
            "maker": (
                "A company, lab or tool account promoting its OWN product, launch or feature. "
                "A person describing how they use someone else's product is not this, and an "
                "account reporting other models' benchmark scores is not this."
            ),
            "junk": (
                "A selling or money-making pitch, job seeking or hiring, spam, a giveaway, a "
                "referral link, or an ad."
            ),
            "none": "Not about AI at all.",
        },
    },
    "kind": {
        "type": "choice",
        "instructions": "What kind of post is `text`?",
        "criteria": {
            "news": "Reports something that happened: a release, a deal, an event.",
            "research": "A paper, study, benchmark or measured experiment.",
            "tool_or_launch": "Presents a tool, product, model or feature someone can use.",
            "how_to": "Teaches how to do something: steps, tips, a guide.",
            "use_story": "Someone's real use of AI and what happened.",
            "opinion": "An argument, view or prediction.",
            "question": "Asks for help, advice or recommendations.",
            "selling": "Sells something, promotes a service or a money-making scheme, or recruits.",
            "not_ai": "Not about AI.",
        },
    },
}


def _key() -> str:
    for line in ENV.read_text(encoding="utf-8").splitlines():
        if line.startswith("OPENROUTER_API_KEY="):
            v = line.split("=", 1)[1].strip().strip('"').strip("'")
            if v:
                return v
    raise SystemExit(f"OPENROUTER_API_KEY is not set in {ENV}")


def _sessions() -> list[Path]:
    out = []
    for p in sorted((DATA / "sessions").glob("*/*.json")):
        if p.name.count(".") == 1:  # x-<id>.json, not .sample.json
            out.append(p)
    return out


def _verdicts() -> dict[str, dict]:
    """The latest verdict per post across platforms; a cleared one is no verdict."""
    out: dict[str, dict] = {}
    for f in sorted((DATA / "state").glob("*-verdicts.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            if d.get("verdict") == "clear":
                out.pop(d["post_id"], None)
            else:
                out[d["post_id"]] = d
    return out


def _posts() -> list[dict]:
    posts = []
    for f in _sessions():
        r = json.loads(f.read_text(encoding="utf-8"))
        for p in r["posts"]:
            if p.get("promoted") is True or not (p.get("text") or "").strip():
                continue
            p = dict(p)
            p["session_id"] = r["session_id"]
            posts.append(p)
    return posts


def _state(p: dict) -> dict:
    m = p.get("media") or {}
    s = {"platform": p["platform"], "author": p.get("author"), "text": p["text"]}
    if p.get("community"):
        s["subreddit"] = p["community"]
    s["media"] = {k: m.get(k) for k in ("photos", "videos", "card") if k in m}
    return s


def cmd_run(limit: int | None) -> None:
    key = _key()
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    out_dir = DATA / "experiments" / f"jev-{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    qtext = json.dumps(QUESTIONS, indent=2, sort_keys=True)
    (out_dir / "questions.json").write_text(qtext, encoding="utf-8")
    meta = {
        "model": MODEL,
        "endpoint": ENDPOINT,
        "threshold": THRESHOLD,
        "questions_sha256": hashlib.sha256(qtext.encode()).hexdigest(),
        "started_at": datetime.now().astimezone().isoformat(),
        "sessions": [f.stem for f in _sessions()],
    }
    (out_dir / "run.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    posts = _posts()[:limit] if limit else _posts()
    cost, failed = 0.0, 0
    with (
        httpx.Client(timeout=60) as c,
        (out_dir / "answers.jsonl").open("w", encoding="utf-8") as w,
    ):
        for i, p in enumerate(posts, 1):
            body = {"model": MODEL, "state": _state(p), "questions": QUESTIONS}
            rec = {
                "post_id": p["post_id"],
                "session_id": p["session_id"],
                "platform": p["platform"],
            }
            for attempt in (1, 2):
                try:
                    r = c.post(ENDPOINT, json=body, headers={"Authorization": f"Bearer {key}"})
                    rec["http_status"] = r.status_code
                    if r.status_code == 200:
                        rec["response"] = r.json()
                        break
                    rec["error"] = r.text[:500]
                except httpx.HTTPError as e:
                    rec["error"] = f"{type(e).__name__}: {e}"[:500]
                if attempt == 1:
                    time.sleep(3)
            if "response" in rec:
                rec.pop("error", None)
                cost += float((rec["response"].get("usage") or {}).get("cost") or 0)
            else:
                failed += 1
            w.write(json.dumps(rec, ensure_ascii=False) + "\n")
            w.flush()
            print(
                f"{i}/{len(posts)} {p['platform']} {rec.get('http_status')} "
                f"{'ok' if 'response' in rec else 'FAILED'}",
                flush=True,
            )
    print(f"run folder: {out_dir}")
    print(f"posts sent: {len(posts)}; failed: {failed}; cost reported by OpenRouter: ${cost:.6f}")


def _answers(run_dir: Path) -> dict[str, dict]:
    out = {}
    for line in (run_dir / "answers.jsonl").read_text(encoding="utf-8").splitlines():
        d = json.loads(line)
        out[d["post_id"]] = d
    return out


def _table(title: str, rows: Counter, cols: list[str], row_order: list[str]) -> list[str]:
    lines = [title, "  " + "code \\ jev".ljust(12) + "".join(c.rjust(10) for c in cols)]
    for r in row_order:
        if any(rows[(r, c)] for c in cols):
            lines.append("  " + r.ljust(12) + "".join(str(rows[(r, c)]).rjust(10) for c in cols))
    return lines


def _auc(pos: list[float], neg: list[float]) -> float | None:
    if not pos or not neg:
        return None
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


def cmd_report(run_dir: Path) -> None:
    ans = _answers(run_dir)
    meta = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    th = meta["threshold"]
    posts = {p["post_id"]: p for p in _posts()}
    verdicts = _verdicts()
    ok = {k: v for k, v in ans.items() if "response" in v}
    builds = Counter(v["response"].get("model") for v in ok.values())
    cost = sum(float((v["response"].get("usage") or {}).get("cost") or 0) for v in ok.values())
    print(
        f"run {run_dir.name}: {len(ans)} posts sent, {len(ok)} answered, "
        f"{len(ans) - len(ok)} failed; builds {dict(builds)}; cost ${cost:.6f}"
    )

    def a(pid: str, q: str):
        return ok[pid]["response"]["answers"].get(q, {})

    # 1. useful against the person's verdicts
    judged = [
        pid
        for pid in ok
        if pid in verdicts and verdicts[pid]["verdict"] in ("useful", "not_useful")
    ]
    print(
        f"\n1. USEFUL: Jev (noul >= {th}) against anooj's verdicts, {len(judged)} judged organic "
        f"posts answered (sample + picked by hand; ads left out)"
    )
    for plat in ("all", "x", "reddit"):
        ids = [pid for pid in judged if plat == "all" or ok[pid]["platform"] == plat]
        if not ids:
            continue

        def score(pred, ids=ids) -> str:
            tp = sum(1 for i in ids if pred(i) and verdicts[i]["verdict"] == "useful")
            fp = sum(1 for i in ids if pred(i) and verdicts[i]["verdict"] != "useful")
            fn = sum(1 for i in ids if not pred(i) and verdicts[i]["verdict"] == "useful")
            tn = len(ids) - tp - fp - fn
            called = tp + fp
            return (
                f"right {tp + tn} of {len(ids)}; called useful {called}, of which useful {tp}; "
                f"found {tp} of {tp + fn} useful"
            )

        useful_n = sum(1 for i in ids if verdicts[i]["verdict"] == "useful")
        print(f"  {plat}: {useful_n} useful of {len(ids)} judged")
        print(
            f"    Jev useful           {score(lambda i: (a(i, 'useful').get('noul') or 0) >= th)}"
        )
        print(f"    Jev tier_1           {score(lambda i: a(i, 'tier').get('choice') == 'tier_1')}")
        print(f"    Jev tier_1/2/3       {score(lambda i: a(i, 'tier').get('choice') in JEV_AI)}")
        print(f"    code Tier 1          {score(lambda i: posts[i]['relevance']['tier'] == '1')}")
        print(
            f"    code Tier 1/2/3      {score(lambda i: posts[i]['relevance']['tier'] in CODE_AI)}"
        )
        pos = [a(i, "useful").get("noul") for i in ids if verdicts[i]["verdict"] == "useful"]
        neg = [a(i, "useful").get("noul") for i in ids if verdicts[i]["verdict"] != "useful"]
        auc = _auc([x for x in pos if x is not None], [x for x in neg if x is not None])
        if auc is not None:
            print(
                f"    ordering: a useful post has the higher Jev probability in {auc:.0%} of "
                f"useful/not-useful pairs ({len(pos)} x {len(neg)} pairs; 50% = chance)"
            )

    # 2. tier by meaning against tier by terms, all answered organic posts
    rows = Counter()
    for pid in ok:
        if pid in posts:
            rows[(str(posts[pid]["relevance"]["tier"]), a(pid, "tier").get("choice") or "?")] += 1
    cols = ["tier_1", "tier_2", "tier_3", "maker", "junk", "none", "?"]
    print()
    for line in _table(
        f"2. TIER: code's tier (rows) against Jev's (columns), all {sum(rows.values())} "
        "answered organic posts; agreement, not accuracy",
        rows,
        cols,
        ["1", "2", "3", "0", "maker", "filtered", "None"],
    ):
        print(line)

    # 3. kind, with the verdicts beside it
    kinds = Counter()
    for pid in ok:
        k = a(pid, "kind").get("choice") or "?"
        v = verdicts.get(pid, {}).get("verdict", "unjudged")
        kinds[(k, v)] += 1
    print("\n3. KIND (no hand labels for it): Jev's kind with anooj's verdict beside it")
    for k in QUESTIONS["kind"]["criteria"]:
        n = sum(kinds[(k, v)] for v in ("useful", "not_useful", "unjudged"))
        if n:
            print(
                f"  {k:15} {n:3} posts: useful {kinds[(k, 'useful')]}, not useful "
                f"{kinds[(k, 'not_useful')]}, unjudged {kinds[(k, 'unjudged')]}"
            )


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("run")
    sp.add_argument("--limit", type=int)
    sp = sub.add_parser("report")
    sp.add_argument("run_dir", type=Path)
    args = ap.parse_args()
    if args.cmd == "run":
        cmd_run(args.limit)
    else:
        cmd_report(args.run_dir)


if __name__ == "__main__":
    sys.exit(main())
