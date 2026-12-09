# ruff: noqa: E501, E402 - a measurement script: report lines kept whole so the output reads as one record; imports follow the path and .env setup.
"""iai-13 content types against anooj's 300 hand-labelled posts, and their reach. COUNTS ONLY.

  py -I docs/measurements/iai-type-labels-2026-12-01.py

Compares the contract at BEFORE (main when the branch was cut) with the checkout's own.
  1. The pools: the 2026-12-01 shown pool (100) and the 2026-11-29 discussion pool (200),
     labelled by anooj, kept private in ~/.claude/mib-collection/ (Reddit / X text).
     Split by sha1(id): even = TUNE (read while writing the patterns), odd = CHECK
     (never read; scored only). The person's labels are fixed; the code's are
     recomputed here with collect.industry_ai.rules.content_type_of.
  2. Reach: every kept post with text on the shared DB (read-only), its type before and
     after, by agent.
"""
import hashlib
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from dotenv import load_dotenv

load_dotenv(REPO / ".env")
import openpyxl
import psycopg

from collect.industry_ai import config as iai_config
from collect.industry_ai.rules import content_type_of
from judge.industry_ai.view import KEYWORD_ARM, WATCH_ARM

BEFORE = "88e1b23"  # main on 2026-12-01 when feat/iai-type-labels was cut
BASE = Path.home() / ".claude" / "mib-collection"
POOLS = [BASE / "2026-12-01" / "shown_pool_100_LABELLED.xlsx", BASE / "2026-11-29" / "discussion_pool_200_LABELLED.xlsx"]
SHOWABLE = {"how_to", "use_case", "tool_or_product", "research", "news"}
# TWO MAPPINGS OF THE PERSON'S LABELS (#703 review, point 3 - every agreement figure
# says which). FOLDED: a tool review is a tool, a post not about using AI should be
# hidden, so its right code type is `discussion`. APART: those two labels are kept as
# their own and agree with no code type (the show-rule script's mapping).
HUMAN = {"use case": "use_case", "how-to": "how_to", "tool review or comparison": "tool_or_product",
         "tool or product launch": "tool_or_product", "research": "research", "news": "news",
         "discussion": "discussion", "not about using AI": "discussion"}
APART = dict(HUMAN, **{"tool review or comparison": "tool_review", "not about using AI": "not_ai"})


def half(pid):
    return "tune" if int(hashlib.sha1(pid.encode()).hexdigest(), 16) % 2 == 0 else "check"


def configs():
    before = subprocess.run(["git", "-C", str(REPO), "show", f"{BEFORE}:contract/industry_ai.yaml"],
                            capture_output=True, check=True).stdout
    with tempfile.NamedTemporaryFile("wb", suffix=".yaml", delete=False) as f:
        f.write(before)
    return {"before": iai_config.load(Path(f.name)), "after": iai_config.load()}


def pools():
    rows = []
    for path in POOLS:
        ws = openpyxl.load_workbook(path, data_only=True)["pool"]
        head = [c.value for c in ws[1]]
        ix = {h: i for i, h in enumerate(head)}
        for r in ws.iter_rows(min_row=2, values_only=True):
            if r[ix["id"]]:
                label = (r[ix["real type (pick)"]] or "").strip()
                rows.append({"id": r[ix["id"]], "human": HUMAN[label], "apart": APART[label],
                             "want": (r[ix["would a reader want it? (yes/no)"]] or "").strip().lower() == "yes"})
    return rows


cfgs = configs()
with psycopg.connect(os.environ["RAILWAY_DATABASE_URL"]) as c:
    c.execute("SET TRANSACTION READ ONLY")
    rows = pools()
    db = {pid: (plat, f"{t or ''}\n{b or ''}".strip()) for pid, plat, t, b in c.execute(
        "select id, platform, title, body from iai_item where id = any(%s)", ([r["id"] for r in rows],)).fetchall()}
    print(f"POOLS: {len(rows)} labelled, {sum(r['id'] in db for r in rows)} found; "
          f"tune {sum(half(r['id']) == 'tune' for r in rows)}, check {sum(half(r['id']) == 'check' for r in rows)}")
    for name, cfg in cfgs.items():
        print(f"\n  contract {name} ({cfg.pipeline_version})")
        for h in ("tune", "check", "all"):
            rs = [r for r in rows if r["id"] in db and (h == "all" or half(r["id"]) == h)]
            ty = {r["id"]: content_type_of(db[r["id"]][1], db[r["id"]][0], cfg)[0] for r in rs}
            agree = sum(ty[r["id"]] == r["human"] for r in rs)
            apart = sum(ty[r["id"]] == r["apart"] for r in rs)
            elig = [r for r in rs if ty[r["id"]] in SHOWABLE]
            tp = sum(r["want"] for r in elig)
            wanted = sum(r["want"] for r in rs)
            print(f"    {h:5s} n={len(rs):3d}  type agrees: folded {agree:3d} ({100 * agree / len(rs):.0f}%), "
                  f"apart {apart:3d} ({100 * apart / len(rs):.0f}%)  typed showable {len(elig):3d}, "
                  f"wanted {tp:3d} (precision {100 * tp / max(1, len(elig)):.0f}%)  recall {tp}/{wanted} ({100 * tp / max(1, wanted):.0f}%)")

    print("\nREACH: kept posts with text on the shared DB, type before -> after")
    for arm, sql in (("AI Watch", WATCH_ARM), ("AI in industries", KEYWORD_ARM)):
        moves, n = Counter(), 0
        for plat, text in c.execute(f"select platform, coalesce(title,'') || chr(10) || coalesce(body,'') from iai_item "
                                    f"where verdict = 'kept' and text_cleared_at is null and {sql}").fetchall():
            n += 1
            a = content_type_of(text.strip(), plat, cfgs["before"])[0]
            b = content_type_of(text.strip(), plat, cfgs["after"])[0]
            if a != b:
                moves[(a, b)] += 1
        print(f"  {arm}: {n} posts, {sum(moves.values())} change type")
        for (a, b), k in moves.most_common():
            print(f"    {a:16s} -> {b:16s} {k}")
