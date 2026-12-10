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
import re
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
    posts = _posts()[:limit] if limit else _posts()
    items = [
        (
            {"post_id": p["post_id"], "session_id": p["session_id"], "platform": p["platform"]},
            _state(p),
        )
        for p in posts
    ]
    _ask_all("jev", items, {"sessions": [f.stem for f in _sessions()]})


def _ask_all(prefix: str, items: list[tuple[dict, dict]], extra: dict) -> Path:
    """One Jev call per (record, state); every request and response kept, line by line."""
    key = _key()
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    out_dir = DATA / "experiments" / f"{prefix}-{stamp}"
    out_dir.mkdir(parents=True, exist_ok=False)
    qtext = json.dumps(QUESTIONS, indent=2, sort_keys=True)
    (out_dir / "questions.json").write_text(qtext, encoding="utf-8")
    meta = {
        "model": MODEL,
        "endpoint": ENDPOINT,
        "threshold": THRESHOLD,
        "questions_sha256": hashlib.sha256(qtext.encode()).hexdigest(),
        "started_at": datetime.now().astimezone().isoformat(),
        **extra,
    }
    (out_dir / "run.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    cost, failed = 0.0, 0
    with (
        httpx.Client(timeout=60) as c,
        (out_dir / "answers.jsonl").open("w", encoding="utf-8") as w,
    ):
        for i, (base, state) in enumerate(items, 1):
            body = {"model": MODEL, "state": state, "questions": QUESTIONS}
            rec = dict(base)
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
                f"{i}/{len(items)} {rec.get('platform')} {rec.get('http_status')} "
                f"{'ok' if 'response' in rec else 'FAILED'}",
                flush=True,
            )
    print(f"run folder: {out_dir}")
    print(f"posts sent: {len(items)}; failed: {failed}; cost reported by OpenRouter: ${cost:.6f}")
    return out_dir


#: The AI Watch pools anooj labelled by hand, oldest first; outside the repo (post text).
#: How each was drawn decides what a rate on it means, so a figure is never pooled
#: across them (docs/measurements/iai-score-bar-2026-12-04.md, "The populations").
POOL_BASE = Path("C:/Users/anooj/.claude/mib-collection")
POOLS = {
    "2026-11-29": ("discussion_pool_200_LABELLED.xlsx", "posts the code typed discussion"),
    "2026-12-01": ("shown_pool_100_LABELLED.xlsx", "posts community trends' show rule passed"),
    "2026-12-04": ("collection_pool_200_LABELLED.xlsx", "stratified draw, 150 kept + 50 dropped"),
    "2026-12-07": ("blind_pool_150_LABELLED.xlsx", "150 kept posts, stratified, labelled blind"),
    "2026-12-07-useful": ("top25_useful_LABELLED.xlsx", "each domain's first 25 under 4 orders"),
}
TYPE_COLS = ("real type (pick)", "what is it? (pick)")
WANT_COL = "would a reader want it? (yes/no)"
SELL_COL = "selling something? (yes/no)"
#: Fixed before the pool run: the cut-off chosen IN SAMPLE on the feed run of 10:13,
#: which these pools test out of sample.
FEED_CUTOFF = 0.2
_FROM_LINK = (
    ("author", re.compile(r"bsky\.app/profile/([^/?#]+)/")),
    ("author", re.compile(r"(?:x|twitter)\.com/([^/?#]+)/status")),
    ("author", re.compile(r"dev\.to/([^/?#]+)/")),
    ("subreddit", re.compile(r"reddit\.com/r/([^/?#]+)")),
)


def _pool_rows() -> dict[str, list[dict]]:
    """Each pool's labelled rows, by column name. Needs openpyxl (run with `py`)."""
    import openpyxl

    out = {}
    for pool, (name, _) in POOLS.items():
        ws = openpyxl.load_workbook(POOL_BASE / pool / name, read_only=True).worksheets[0]
        rows = list(ws.iter_rows(values_only=True))
        head = [str(h) if h is not None else "" for h in rows[0]]
        out[pool] = [dict(zip(head, r, strict=False)) for r in rows[1:] if r and r[1] is not None]
    return out


def _type_of(row: dict) -> str | None:
    for c in TYPE_COLS:
        if row.get(c):
            return str(row[c]).strip()
    return None


def _pool_state(row: dict) -> dict:
    s = {"platform": row.get("platform"), "text": row.get("text") or ""}
    link = str(row.get("link") or "")
    for key, rx in _FROM_LINK:
        m = rx.search(link)
        if m and key not in s:
            s[key] = m.group(1)
    return s


def cmd_pools(limit: int | None) -> None:
    seen: dict[str, tuple[dict, dict]] = {}
    for pool, rows in _pool_rows().items():
        for row in rows:
            pid = str(row["id"])
            if pid in seen:
                seen[pid][0]["pools"].append(pool)
            elif (row.get("text") or "").strip():
                seen[pid] = (
                    {"post_id": pid, "platform": row.get("platform"), "pools": [pool]},
                    _pool_state(row),
                )
    items = list(seen.values())[:limit] if limit else list(seen.values())
    _ask_all("jev-pools", items, {"pools": {p: f"{n} - {why}" for p, (n, why) in POOLS.items()}})


def _scored(ids: list[str], wanted: set[str], pred) -> str:
    tp = sum(1 for i in ids if pred(i) and i in wanted)
    called = sum(1 for i in ids if pred(i))
    return (
        f"called useful {called}, of which wanted {tp}; "
        f"found {tp} of {sum(1 for i in ids if i in wanted)} wanted"
    )


def cmd_pools_report(run_dir: Path) -> None:
    ans = {k: v for k, v in _answers(run_dir).items() if "response" in v}
    allrecs = _answers(run_dir)
    rows = _pool_rows()
    cost = sum(float((v["response"].get("usage") or {}).get("cost") or 0) for v in ans.values())
    print(
        f"run {run_dir.name}: {len(allrecs)} distinct posts sent, {len(ans)} answered, "
        f"{len(allrecs) - len(ans)} failed; cost ${cost:.6f}"
    )

    def a(pid: str, q: str) -> dict:
        return ans[pid]["response"]["answers"].get(q, {})

    def noul(pid: str) -> float:
        return a(pid, "useful").get("noul") or 0

    print(
        f"\n1. WANTED: Jev's useful against anooj's 'would a reader want it?', per pool "
        f"(never pooled: each was drawn differently). Cut-off {THRESHOLD} was fixed before "
        f"any run; {FEED_CUTOFF} was chosen on the feed run, so it is out of sample here."
    )
    for pool, prow in rows.items():
        ids = [str(r["id"]) for r in prow if str(r["id"]) in ans]
        wanted = {str(r["id"]) for r in prow if str(r.get(WANT_COL) or "").lower() == "yes"}
        missing = len(prow) - len(ids)
        print(
            f"  {pool} ({POOLS[pool][1]}): {len(wanted & set(ids))} wanted of {len(ids)} "
            f"answered{f'; {missing} rows not answered' if missing else ''}"
        )
        print(
            f"    Jev useful >= {THRESHOLD}   "
            f"{_scored(ids, wanted, lambda i: noul(i) >= THRESHOLD)}"
        )
        print(
            f"    Jev useful >= {FEED_CUTOFF}   "
            f"{_scored(ids, wanted, lambda i: noul(i) >= FEED_CUTOFF)}"
        )
        print(
            f"    Jev tier_1           "
            f"{_scored(ids, wanted, lambda i: a(i, 'tier').get('choice') == 'tier_1')}"
        )
        auc = _auc([noul(i) for i in ids if i in wanted], [noul(i) for i in ids if i not in wanted])
        if auc is not None:
            print(
                f"    ordering: a wanted post has the higher Jev probability in {auc:.0%} of "
                f"wanted/not-wanted pairs (50% = chance)"
            )

    # 2. type: anooj's type (first pool's label) against Jev's kind, distinct posts
    first: dict[str, dict] = {}
    for prow in rows.values():
        for r in prow:
            first.setdefault(str(r["id"]), r)
    tab = Counter()
    for pid in ans:
        if pid in first:
            tab[(_type_of(first[pid]) or "?", a(pid, "kind").get("choice") or "?")] += 1
    kinds = list(QUESTIONS["kind"]["criteria"])
    types = sorted({t for t, _ in tab}, key=lambda t: -sum(tab[(t, k)] for k in kinds))
    print(
        f"\n2. TYPE: anooj's type (rows) against Jev's kind (columns), {sum(tab.values())} "
        "distinct answered posts; a post in two pools counts once, with its first label"
    )
    print("  " + "".ljust(26) + "".join(k[:8].rjust(9) for k in kinds))
    for t in types:
        print("  " + t[:26].ljust(26) + "".join(str(tab[(t, k)]).rjust(9) for k in kinds))

    # 3. the two kinds stage 7 most needs: selling, and not about AI
    sell = [pid for pid in ans if pid in first and first[pid].get(SELL_COL) is not None]
    s_yes = {pid for pid in sell if str(first[pid][SELL_COL]).lower() == "yes"}
    j_sell = {
        pid
        for pid in sell
        if a(pid, "kind").get("choice") == "selling" or a(pid, "tier").get("choice") == "junk"
    }
    print(
        f"\n3. SELLING (pools that asked it; {len(sell)} posts, {len(s_yes)} labelled selling): "
        f"Jev says selling or junk on {len(j_sell)}, "
        f"of which labelled selling {len(j_sell & s_yes)}; "
        f"finds {len(j_sell & s_yes)} of {len(s_yes)}"
    )
    typed = [pid for pid in ans if pid in first and _type_of(first[pid])]
    n_yes = {pid for pid in typed if "not about" in (_type_of(first[pid]) or "")}
    j_no = {
        pid
        for pid in typed
        if a(pid, "kind").get("choice") == "not_ai" or a(pid, "tier").get("choice") == "none"
    }
    print(
        f"   NOT ABOUT AI ({len(typed)} typed posts, {len(n_yes)} labelled 'not about using AI'): "
        f"Jev says not about AI on {len(j_no)}, of which labelled so {len(j_no & n_yes)}; "
        f"finds {len(j_no & n_yes)} of {len(n_yes)}"
    )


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
    sp = sub.add_parser("pools")
    sp.add_argument("--limit", type=int)
    sp = sub.add_parser("pools-report")
    sp.add_argument("run_dir", type=Path)
    args = ap.parse_args()
    if args.cmd == "run":
        cmd_run(args.limit)
    elif args.cmd == "pools":
        cmd_pools(args.limit)
    elif args.cmd == "pools-report":
        cmd_pools_report(args.run_dir)
    else:
        cmd_report(args.run_dir)


if __name__ == "__main__":
    sys.exit(main())
