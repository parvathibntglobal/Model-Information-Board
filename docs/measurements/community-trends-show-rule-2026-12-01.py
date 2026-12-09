# ruff: noqa: E501, E402 - a measurement script: report lines kept whole so the output reads as one record; imports follow the path and .env setup.
"""Measure the show rule against the two hand-labelled pools. Counts only; no post text printed.

Shown pool (2026-12-01): 100 posts the rule PASSES -> precision ("would a reader want it?" = yes).
Discussion pool (2026-11-29): 200 kept posts the code typed `discussion` -> what the type gate HIDES.
Code labels are joined from the shared DB (read-only) by id, at their CURRENT state.
"""
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]  # the checkout this file sits in
sys.path.insert(0, str(REPO))
from dotenv import load_dotenv

load_dotenv(REPO / ".env")  # reads RAILWAY_DATABASE_URL, read-only below
import openpyxl
import psycopg

from judge import community_trends as ct
from judge.industry_ai.view import WATCH_ARM

BASE = Path.home() / ".claude" / "mib-collection"  # the private pools (#703 review, point 7)
R = ct.rules()
WANT = set(R["show"]["types"])
HIDE = set(R["show"]["hide_flags"])
# The labellers' type names -> the code's content types.
TYPE_MAP = {"use case": "use_case", "how-to": "how_to", "tool review or comparison": "tool_review",
            "tool or product launch": "tool_or_product", "research": "research", "news": "news",
            "discussion": "discussion", "not about using AI": "not_ai"}


def read(path):
    ws = openpyxl.load_workbook(path, data_only=True)["pool"]
    head = [c.value for c in ws[1]]
    ix = {h: i for i, h in enumerate(head)}
    rows = []
    for r in ws.iter_rows(min_row=2, values_only=True):
        if r[ix["id"]] is None:
            continue
        rows.append({"id": r[ix["id"]], "platform": r[ix["platform"]], "arm": r[ix.get("arm", 0)] if "arm" in ix else None,
                     "type": (r[ix["real type (pick)"]] or "").strip(),
                     "want": (r[ix["would a reader want it? (yes/no)"]] or "").strip().lower(),
                     "note": bool(r[ix["note"]]) if "note" in ix else False})
    return head, rows


def pct(a, b):
    return f"{a}/{b} ({100 * a / b:.0f}%)" if b else f"{a}/0"


def wilson(k, n, z=1.96):
    if not n:
        return (None, None)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return (round(100 * (c - h)), round(100 * (c + h)))


with psycopg.connect(os.environ["RAILWAY_DATABASE_URL"]) as c:
    c.execute("SET TRANSACTION READ ONLY")

    def code(ids):
        out = {}
        for pid, ctype, flags, domains, verdict, watch in c.execute(
                f"select id, content_type, flags, domains, verdict, ({WATCH_ARM}) from iai_item where id = any(%s)",
                (list(ids),)).fetchall():
            out[pid] = {"ctype": ctype, "flags": set(flags or []), "domains": set(domains or []),
                        "verdict": verdict, "watch": watch}
        return out

    for name, path in (("SHOWN pool", BASE / "2026-12-01" / "shown_pool_100_LABELLED.xlsx"),
                       ("DISCUSSION pool", BASE / "2026-11-29" / "discussion_pool_200_LABELLED.xlsx")):
        head, rows = read(path)
        db = code(r["id"] for r in rows)
        print(f"\n===== {name}: {len(rows)} rows; columns {head}")
        print("labels filled: type", sum(1 for r in rows if r["type"]), " want", sum(1 for r in rows if r["want"] in ("yes", "no")),
              " other want values", Counter(r["want"] for r in rows if r["want"] not in ("yes", "no")))
        print("ids not found in DB:", sum(1 for r in rows if r["id"] not in db))
        lab = [r for r in rows if r["want"] in ("yes", "no")]
        yes = sum(r["want"] == "yes" for r in lab)
        print("WANT yes:", pct(yes, len(lab)), " 95% interval", wilson(yes, len(lab)))
        by = defaultdict(lambda: [0, 0])
        for r in lab:
            k = (r["arm"] or ("watch" if db.get(r["id"], {}).get("watch") else "keyword"), r["platform"])
            by[k][0] += r["want"] == "yes"
            by[k][1] += 1
        for k in sorted(by):
            print("   ", k, pct(*by[k]))
        print("real types:", Counter(r["type"] for r in rows).most_common())
        print("want by real type:", {t: pct(sum(r["want"] == "yes" for r in lab if r["type"] == t), sum(1 for r in lab if r["type"] == t))
                                     for t in Counter(r["type"] for r in lab)})
        if name.startswith("SHOWN"):
            agree = Counter()
            for r in rows:
                d = db.get(r["id"])
                if d and r["type"]:
                    agree[(d["ctype"], TYPE_MAP.get(r["type"], r["type"]))] += 1
            same = sum(n for (a, b), n in agree.items() if a == b)
            print("code type == labelled type:", pct(same, sum(agree.values())))
            print("code type -> labelled type:", sorted(agree.items(), key=lambda kv: -kv[1])[:15])
            print("still passing the rule today:", sum(1 for r in rows if (d := db.get(r["id"])) and d["verdict"] == "kept"
                                                     and d["ctype"] in WANT and not d["flags"] & HIDE and "personal" not in d["domains"]))
        else:
            # Would the rule have shown it, if not for the type? (platform shown + no hide flag)
            showable_platform = {"reddit", "x", "hackernews"}
            cand = [r for r in lab if r["platform"] in showable_platform and (d := db.get(r["id"])) and not d["flags"] & HIDE
                    and "personal" not in d["domains"]]
            cy = sum(r["want"] == "yes" for r in cand)
            print("hidden ONLY by the type gate (shown platform, no hide flag):", len(cand), " of them want=yes:", pct(cy, len(cand)))
            rt = Counter(r["type"] for r in lab if r["want"] == "yes")
            print("  the wanted ones' real types:", rt.most_common())
            print("current code type of pool rows:", Counter(db[r["id"]]["ctype"] for r in rows if r["id"] in db).most_common())
            fl = Counter(f for r in rows if r["id"] in db for f in db[r["id"]]["flags"] & HIDE)
            print("hide flags on pool rows:", fl.most_common())
            print("want among flagged rows:", pct(sum(r["want"] == "yes" for r in lab if db.get(r["id"], {}).get("flags", set()) & HIDE),
                                                  sum(1 for r in lab if db.get(r["id"], {}).get("flags", set()) & HIDE)))
