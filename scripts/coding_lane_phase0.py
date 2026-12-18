"""Phase 0 of the coding lane: what we already hold, and a blind pool for anooj to label.

THE 2026-12-11 RUN used topic `system_prompts` at commit 879fc7c1; the topic was
widened and renamed `agent_instructions` the same day (anooj: "widen the topic"),
so a re-run here reads the wider topic and is not comparable to that run.

READ-ONLY over the shared database (`iai_item`, the only stored posts with whole
bodies); it fetches nothing and writes no row. Outputs go OUTSIDE the repository,
because they hold post text (Reddit and X words never enter the repo):

    <out>/snapshot.jsonl     every prefiltered post, as read (the persisted run)
    <out>/code_view.jsonl    per post: platforms, topic terms, signals, words
    <out>/summary.json       the counts below, each with its population
    <out>/pool_UNLABELLED.xlsx, pool_ids.txt, manifest.json

THE POPULATION. Every AI Watch post (`iai_item` rows a watch list found,
judge/industry_ai/view.py WATCH_ARM; anooj on #760, 2026-12-15: the old keyword
search's posts are an archive no reader uses) whose text has not been cleared and
whose title or body contains one of the prefilter strings (a plain substring
prefilter; the contract's matcher then decides). Runs before 2026-12-15 read every
stored row, the keyword archive included, so their counts are not comparable.
That is whatever AI Watch happened to collect from its watch lists on the date of the run: it is
NOT a sample of what people write about system prompts, and no rate from it may
be read as one (rule 7).

THE POOL is blind: no code label, signal, verdict or score is in the workbook;
they are joined back by id after labelling. Drawn with md5(id || seed), so it is
repeatable, stratified among matched posts by source platform x length band x
whether a coding platform is named (`draw_pool`), plus a near-miss stratum (a
general term with no platform named) to check what the matcher leaves out.

Needs openpyxl, which the project venv lacks; the system `py` has it, psycopg,
yaml and python-dotenv (as the Industry AI pool exports did):

    py -3 scripts/coding_lane_phase0.py --out <dir> --pool 100
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from dotenv import dotenv_values

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from collect.coding_lane.config import CONTRACT, load  # noqa: E402
from collect.coding_lane.rules import (  # noqa: E402
    platforms_found,
    signals_of,
    topic_match,
    word_count,
)
from judge.industry_ai.view import WATCH_ARM  # noqa: E402

SEED = "coding-sysprompts-2026-12-11"
#: Plain lowercase substrings, no regex: a broad net the matcher narrows.
PREFILTER = (
    "system prompt",
    "claude.md",
    "agents.md",
    "gemini.md",
    "cursorrules",
    "cursor/rules",
    "cursor rules",
    "copilot-instructions",
    ".github/instructions",
    "clinerules",
    "windsurfrules",
    "roo/rules",
    "kilocode/rules",
    "kiro/steering",
    "steering file",
    "custom instructions",
    "rules file",
    "instruction file",
    "instructions file",
    "project rules",
    "user rules",
    "global rules",
    "memory file",
    "conventions.md",
    "prompt files",
    "output style",
)
TEXT_CUT = 6000
NEAR_MISS_N = 10

KINDS = [
    "experience or setup write-up",
    "how-to or guide",
    "shared example or template",
    "tool or product launch",
    "question or help request",
    "news",
    "opinion or discussion",
    "promotion or ad",
    "not about this topic",
]


HOW_TO_LABEL = """
SYSTEM PROMPTS POOL (2026-12-11): posts the board already holds that may be about
system prompts or AI coding instruction files (CLAUDE.md, AGENTS.md, .cursorrules,
Copilot instructions ...).
The sheet shows no code label, score or signal, so the labels are blind. Answer from
the text (and the link when the text is cut). Leave a cell empty if you cannot decide,
and say why in 'note'.

about system prompts or instruction files?
  yes = that is what the post is about; partly = it is one part of a wider post;
  no = it only mentions one in passing, or not at all.
what is it?
  experience or setup write-up = the author describes what they set up and what happened;
  how-to or guide = teaches a way to do it;
  shared example or template = mainly shares a file or prompt;
  tool or product launch; question or help request; news; opinion or discussion;
  promotion or ad; not about this topic.
substantial enough to build a guide from?
  yes if a writer making 'System prompts for coding agents: what works' would want this
  post among the sources: specific, concrete, worth quoting.
reads as AI-written filler?
  yes if it reads as generated text with little behind it, whatever its length.
first-hand?
  yes if the author did it themselves (I / we set up ...); no if relayed or general.
"""


def band(sig: set[str]) -> str:
    if "length_unknown" in sig:
        return "length unknown"
    return "under floor" if "under_floor" in sig else "at or above floor"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument(
        "--pool", type=int, required=True, help="matched posts in the pool (near-misses added)"
    )
    ap.add_argument("--env", type=Path, default=Path("C:/Users/anooj/Model-Information-Board/.env"))
    args = ap.parse_args()
    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    sys.stdout.reconfigure(encoding="utf-8")
    cfg = load()
    topic = cfg.topics["agent_instructions"]

    url = dotenv_values(args.env)["RAILWAY_DATABASE_URL"]
    where = " OR ".join(
        ["strpos(lower(coalesce(title,'') || ' ' || coalesce(body,'')), %s) > 0"] * len(PREFILTER)
    )
    with psycopg.connect(
        url,
        connect_timeout=20,
        options="-c statement_timeout=300000 -c default_transaction_read_only=on",
    ) as c:
        cut = c.execute("SELECT now()").fetchone()[0]
        total_sql = f"SELECT count(*) FROM iai_item WHERE text_cleared_at IS NULL AND {WATCH_ARM}"
        total = c.execute(total_sql).fetchone()[0]
        rows = c.execute(
            f"""SELECT id, platform, url, created_at, first_seen_at,
                       coalesce(title,''), coalesce(body,''), verdict, engagement
                FROM iai_item WHERE text_cleared_at IS NULL AND {WATCH_ARM} AND ({where})""",
            PREFILTER,
        ).fetchall()

    snap, view = [], []
    for pid, plat, link, created, seen, title, body, verdict, eng in rows:
        snap.append(
            {
                "id": pid,
                "platform": plat,
                "url": link,
                "created_at": created.isoformat() if created else None,
                "first_seen_at": seen.isoformat() if seen else None,
                "title": title,
                "body": body,
                "verdict": verdict,
                "engagement": eng,
            }
        )
        text = f"{title}\n{body}"
        plats = platforms_found(text, cfg)
        m = topic_match(text, topic, plats, cfg.beside_ai)
        sig = signals_of(title, body, plat, cfg)
        view.append(
            {
                "id": pid,
                "platform": plat,
                "platforms": plats,
                "strong": m["strong"],
                "with_platform": m["with_platform"],
                "matched": m["matched"],
                "near_miss": (not m["matched"]) and bool(m["with_platform"]),
                "words": word_count(text),
                "signals": sorted(sig),
                "band": band(sig),
            }
        )
    write_jsonl(out / "snapshot.jsonl", snap)
    write_jsonl(out / "code_view.jsonl", view)

    matched = [v for v in view if v["matched"]]
    summary = {
        "run_at": cut.isoformat(),
        "contract": str(CONTRACT.name),
        "pipeline_version": cfg.pipeline_version,
        "commit": git_head(),
        "population": (
            f"AI Watch posts (iai_item rows a watch list found) with uncleared text on "
            f"the shared DB at {cut:%Y-%m-%d %H:%MZ}"
        ),
        "population_n": total,
        "prefiltered": len(view),
        "matched": len(matched),
        "matched_by_strong_term": sum(bool(v["strong"]) for v in matched),
        "matched_only_by_general_term_plus_platform": sum(not v["strong"] for v in matched),
        "near_miss_general_term_no_platform": sum(v["near_miss"] for v in view),
        "matched_by_source_platform": Counter(v["platform"] for v in matched).most_common(),
        "matched_by_length_band": Counter(v["band"] for v in matched).most_common(),
        "matched_naming_each_coding_platform": Counter(
            p for v in matched for p in v["platforms"]
        ).most_common(),
        "matched_naming_no_coding_platform": sum(not v["platforms"] for v in matched),
        "strong_terms": Counter(t for v in matched for t in v["strong"]).most_common(),
        "general_terms": Counter(t for v in matched for t in v["with_platform"]).most_common(),
        "signals_among_matched": Counter(s for v in matched for s in v["signals"]).most_common(),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")
    print(json.dumps(summary, indent=1, default=str))

    by_id = {s["id"]: s for s in snap}
    picked, strata = draw_pool(matched, [v for v in view if v["near_miss"]], args.pool)
    write_pool(out, picked, by_id)
    (out / "pool_ids.txt").write_text("\n".join(v["id"] for v in picked) + "\n", encoding="utf-8")
    manifest = {
        "created": datetime.now(UTC).isoformat(),
        "window_end": cut.isoformat(),
        "seed": SEED,
        "commit": git_head(),
        "n": len(picked),
        "strata": strata,
        "kinds": KINDS,
        "population": summary["population"],
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(f"\npool: {len(picked)} posts")
    for s in strata:
        print(" ", s)


def draw_pool(matched: list[dict], near: list[dict], n: int) -> tuple[list[dict], list[dict]]:
    """Cells among matched posts: source platform x length band x whether a coding
    platform is named. One post per cell, the rest in proportion to the SQUARE ROOT
    of cell size, so a large cell (198 GitHub issues naming AGENTS.md and no coding
    platform, most of them passing mentions) is measured without taking half the
    pool. Each stratum's population is recorded, so a figure can be reweighted to
    the whole. Then NEAR_MISS_N near-misses. md5 order inside a cell."""
    cells = defaultdict(list)
    for v in matched:
        named = "names a coding platform" if v["platforms"] else "names none"
        cells[(v["platform"], v["band"], named)].append(v)
    sizes = {k: len(v) for k, v in cells.items()}
    roots = {k: math.sqrt(s) for k, s in sizes.items()}
    rest = max(0, n - len(cells))
    alloc = {k: min(sizes[k], 1 + math.floor(rest * roots[k] / sum(roots.values()))) for k in cells}
    while sum(alloc.values()) < n and any(alloc[k] < sizes[k] for k in cells):
        for k in sorted(cells, key=lambda k: -roots[k]):  # remainder, largest roots first
            if sum(alloc.values()) >= n:
                break
            if alloc[k] < sizes[k]:
                alloc[k] += 1
    key = lambda v: hashlib.md5((v["id"] + SEED).encode()).hexdigest()  # noqa: E731
    picked, strata = [], []
    for k in sorted(cells):
        take = sorted(cells[k], key=key)[: alloc[k]]
        picked += take
        strata.append(
            {
                "group": "matched",
                "platform": k[0],
                "band": k[1],
                "coding_platform": k[2],
                "population": sizes[k],
                "sampled": len(take),
            }
        )
    nm = sorted(near, key=key)[:NEAR_MISS_N]
    picked += nm
    strata.append({"group": "near_miss", "population": len(near), "sampled": len(nm)})
    picked.sort(key=key)  # one shuffle over everything: no block shows its stratum
    return picked, strata


def write_pool(out: Path, picked: list[dict], by_id: dict) -> None:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "pool"
    head = [
        "n",
        "id",
        "platform",
        "posted",
        "link",
        "text",
        "about system prompts or instruction files? (yes/partly/no)",
        "what is it? (pick)",
        "substantial enough to build a guide from? (yes/no)",
        "reads as AI-written filler? (yes/no/can't tell)",
        "first-hand? (yes/no/can't tell)",
        "note",
    ]
    ws.append(head)
    for i, v in enumerate(picked, 1):
        s = by_id[v["id"]]
        text = "\n\n".join(p for p in (s["title"].strip(), s["body"].strip()) if p)
        if len(text) > TEXT_CUT:
            text = text[:TEXT_CUT] + f" …[cut at {TEXT_CUT:,} characters; the link has the rest]"
        ws.append(
            [
                i,
                s["id"],
                s["platform"],
                (s["created_at"] or "")[:10],
                s["url"],
                text,
                None,
                None,
                None,
                None,
                None,
                None,
            ]
        )
    n = len(picked)
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="EEEEEE")
    widths = (5, 24, 11, 11, 34, 100, 20, 26, 20, 20, 16, 30)
    for col, w in zip("ABCDEFGHIJKL", widths, strict=True):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=2, max_row=n + 1):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "G2"

    def dv(formula: str, rng: str) -> None:
        v = DataValidation(type="list", formula1=formula, allow_blank=True)
        v.error = "Pick one of the listed answers."
        ws.add_data_validation(v)
        v.add(rng)

    dv('"yes,partly,no"', f"G2:G{n + 1}")
    dv('"' + ",".join(KINDS) + '"', f"H2:H{n + 1}")
    dv('"yes,no"', f"I2:I{n + 1}")
    dv('"yes,no,can\'t tell"', f"J2:J{n + 1}")
    dv('"yes,no,can\'t tell"', f"K2:K{n + 1}")

    how = wb.create_sheet("how to label")
    how.column_dimensions["A"].width = 120
    for line in HOW_TO_LABEL.strip("\n").splitlines():
        how.append([line])
    wb.save(out / "pool_UNLABELLED.xlsx")


def write_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")


def git_head() -> str:
    return subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        capture_output=True,
        text=True,
        cwd=Path(__file__).resolve().parents[1],
    ).stdout.strip()


if __name__ == "__main__":
    main()
