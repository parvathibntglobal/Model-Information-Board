"""Build the Kite Pulse ads keyword workbook from the keyword sheet.

Reads web/src/kitepulse/shared/data/sheet.json (generated from the Keyword
Research workbook) and writes an Excel file for planning Google Ads:
one row per ad-suitable keyword with its landing page, plus empty columns
for trend, search volume and CPC that are filled by hand later.

Ad-suitable = SEO rows with Commercial or Transactional intent. Informational
and AEO rows stay with SEO; they are not ad keywords.

Blank means "not checked yet" and is never written as 0 or "No data".

The script refuses to overwrite an existing workbook, because the trend,
volume and CPC columns are filled by hand. Use --out for a new file, or
--force to replace it.

    python web/src/kitepulse/outreach/ads/build_ads_sheet.py
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from urllib.parse import quote

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

KP = Path(__file__).resolve().parents[2]
SHEET = KP / "shared" / "data" / "sheet.json"
PROTOTYPES = KP / "site-preview" / "prototypes"
DEFAULT_OUT = KP / "docs" / "Kite Pulse - Ads Keywords.xlsx"

AD_INTENTS = {"Commercial", "Transactional"}
TREND_CHOICES = ["Rising", "Stable", "Falling", "Seasonal", "Too little data"]
DECISION_CHOICES = ["Include", "Test", "Skip"]

HEADER_FILL = PatternFill("solid", fgColor="1F3864")
HEADER_FONT = Font(bold=True, color="FFFFFF")
HAND_FILL = PatternFill("solid", fgColor="FFF2CC")  # columns filled by hand

KEYWORD_COLUMNS = [
    # (header, width, filled by hand?)
    ("#", 6, False),
    ("Campaign", 24, False),
    ("Keyword", 46, False),
    ("Match type", 12, False),
    ("Intent", 13, False),
    ("Relevance (1-3)", 10, False),
    ("Role", 11, False),
    ("Landing page", 44, False),
    ("Page type", 16, False),
    ("Page priority", 9, False),
    ("Page built in preview", 14, False),
    ("Trend (12 months)", 16, True),
    ("Trend checked on", 14, True),
    ("Google Trends link", 18, False),
    ("Monthly searches", 12, True),
    ("CPC (USD)", 10, True),
    ("Competition", 12, True),
    ("Decision", 11, True),
    ("Notes", 40, True),
]


def page_built(url: str, prototypes: set[str]) -> str:
    if url == "/":
        return "Yes (home)"
    slug = url.strip("/").split("/")[-1]
    return "Yes" if slug in prototypes else "No"


def match_type(row: dict) -> str:
    # Main keywords are the exact term the page is built for; the rest start as
    # phrase match. Broad match is left out on purpose for a small test budget.
    return "Exact" if row["role"] == "Main" else "Phrase"


def trends_link(keyword: str) -> str:
    return (
        "https://trends.google.com/trends/explore?date=today%2012-m&q="
        + quote(keyword)
    )


def style_header(ws, columns) -> None:
    for i, (name, width, _hand) in enumerate(columns, start=1):
        cell = ws.cell(row=1, column=i, value=name)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.row_dimensions[1].height = 32
    ws.freeze_panes = "D2"


def build(out: Path) -> dict:
    data = json.loads(SHEET.read_text(encoding="utf-8"))
    pages = {p["url"]: p for p in data["pages"]}
    prototypes = {p.stem for p in PROTOTYPES.glob("*.html")}

    rows = [
        k
        for k in data["keywords"]
        if k["type"] == "SEO" and k["intent"] in AD_INTENTS and k["url"]
    ]
    role_order = {"Main": 0, "Secondary": 1}
    rows.sort(
        key=lambda k: (
            k["group"] or "",
            -int(k["relevance"] or 0),
            role_order.get(k["role"], 2),
            k["keyword"].lower(),
        )
    )

    wb = Workbook()

    # --- Keywords -----------------------------------------------------------
    ws = wb.active
    ws.title = "Keywords"
    style_header(ws, KEYWORD_COLUMNS)
    hand_cols = [i for i, c in enumerate(KEYWORD_COLUMNS, start=1) if c[2]]
    for n, k in enumerate(rows, start=1):
        page = pages.get(k["url"], {})
        values = [
            n,
            k["group"],
            k["keyword"],
            match_type(k),
            k["intent"],
            int(k["relevance"]) if k["relevance"] else None,
            k["role"],
            k["url"],
            page.get("type") or k["page_type"],
            page.get("priority"),
            page_built(k["url"], prototypes),
            None, None, None, None, None, None, None, None,
        ]
        r = n + 1
        for c, v in enumerate(values, start=1):
            ws.cell(row=r, column=c, value=v)
        link = ws.cell(row=r, column=14, value="Open in Trends")
        link.hyperlink = trends_link(k["keyword"])
        link.font = Font(color="0563C1", underline="single")
        for c in hand_cols:
            ws.cell(row=r, column=c).fill = HAND_FILL
    last = len(rows) + 1
    ws.auto_filter.ref = f"A1:{get_column_letter(len(KEYWORD_COLUMNS))}{last}"

    trend_dv = DataValidation(
        type="list", formula1='"' + ",".join(TREND_CHOICES) + '"', allow_blank=True
    )
    decision_dv = DataValidation(
        type="list", formula1='"' + ",".join(DECISION_CHOICES) + '"', allow_blank=True
    )
    date_dv = DataValidation(type="date", operator="greaterThan", formula1="45000",
                             allow_blank=True)
    ws.add_data_validation(trend_dv)
    ws.add_data_validation(decision_dv)
    ws.add_data_validation(date_dv)
    trend_dv.add(f"L2:L{last}")
    date_dv.add(f"M2:M{last}")
    decision_dv.add(f"R2:R{last}")
    for r in range(2, last + 1):
        ws.cell(row=r, column=13).number_format = "yyyy-mm-dd"
        ws.cell(row=r, column=16).number_format = "0.00"

    # --- Landing pages ------------------------------------------------------
    lp = wb.create_sheet("Landing pages")
    lp_cols = [
        ("Landing page", 44, False),
        ("Page type", 16, False),
        ("Page priority", 9, False),
        ("Main keyword", 40, False),
        ("Ad keywords", 10, False),
        ("Page built in preview", 14, False),
        ("Rising keywords", 10, False),
    ]
    style_header(lp, lp_cols)
    lp.freeze_panes = "B2"
    by_url: dict[str, int] = {}
    for k in rows:
        by_url[k["url"]] = by_url.get(k["url"], 0) + 1
    urls = sorted(by_url, key=lambda u: (pages.get(u, {}).get("priority") or "P9", u))
    for i, url in enumerate(urls, start=2):
        page = pages.get(url, {})
        lp.cell(row=i, column=1, value=url)
        lp.cell(row=i, column=2, value=page.get("type"))
        lp.cell(row=i, column=3, value=page.get("priority"))
        lp.cell(row=i, column=4, value=page.get("main"))
        # Counted live from the Keywords tab, so they follow any edits there.
        lp.cell(row=i, column=5, value=f'=COUNTIF(Keywords!H:H,A{i})')
        lp.cell(row=i, column=6, value=page_built(url, prototypes))
        lp.cell(row=i, column=7,
                value=f'=COUNTIFS(Keywords!H:H,A{i},Keywords!L:L,"Rising")')
    lp.auto_filter.ref = f"A1:G{len(urls) + 1}"

    # --- Negatives ----------------------------------------------------------
    neg = wb.create_sheet("Negative keywords")
    neg_cols = [("Negative keyword", 46, False), ("Level", 12, False),
                ("Why", 70, False)]
    style_header(neg, neg_cols)
    neg.freeze_panes = "A2"
    for i, a in enumerate(data["avoid"], start=2):
        neg.cell(row=i, column=1, value=a["keyword"])
        neg.cell(row=i, column=2, value="Account")
        neg.cell(row=i, column=3, value=a["why"])

    # --- How to use ---------------------------------------------------------
    about = wb.create_sheet("How to use", 0)
    about.column_dimensions["A"].width = 110
    today = dt.date.today().isoformat()
    lines = [
        ("Kite Pulse - Ads Keywords", True),
        (f"Generated {today} from shared/data/sheet.json "
         f"(keyword sheet imported {data['source']['imported_on']}).", False),
        (f"{len(rows)} keywords: SEO rows with Commercial or Transactional intent. "
         "Informational and AEO rows are left for SEO pages, not ads.", False),
        ("", False),
        ("Yellow columns are filled by hand. Blank means NOT CHECKED YET - "
         "never read a blank as zero or as 'no trend'.", True),
        ("", False),
        ("Trend (12 months): click 'Open in Trends' (Google Trends, free, no "
         "account). Pick Rising / Stable / Falling / Seasonal / Too little data, "
         "and put today's date in 'Trend checked on'.", False),
        ("Tip: compare up to 5 keywords from the same campaign in one Trends "
         "chart - Trends shows relative interest, not search counts.", False),
        ("Monthly searches, CPC, Competition: from Google Ads Keyword Planner "
         "once the account exists.", False),
        ("Decision: Include / Test / Skip, after trend and volume are filled.", False),
        ("Match type: Exact for each page's main keyword, Phrase for the rest. "
         "No broad match during the test.", False),
        ("Page built in preview: a finished page exists in the internal preview. "
         "No page is public yet - ads need the Kite Pulse domain live first.", False),
        ("", False),
        ("Negative keywords: from the sheet's 'avoid' list. Add search terms "
         "that waste clicks here once ads run.", False),
        ("Regenerate: python web/src/kitepulse/outreach/ads/build_ads_sheet.py "
         "--out <new file>.  It will not overwrite this file (hand-filled "
         "columns would be lost).", False),
    ]
    for i, (text, bold) in enumerate(lines, start=1):
        cell = about.cell(row=i, column=1, value=text)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        if bold:
            cell.font = Font(bold=True, size=14 if i == 1 else 11)

    wb.save(out)
    return {
        "keywords": len(rows),
        "landing_pages": len(urls),
        "pages_built": sum(1 for u in urls if page_built(u, prototypes) != "No"),
        "negatives": len(data["avoid"]),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--force", action="store_true",
                    help="replace an existing workbook (hand-filled data is lost)")
    args = ap.parse_args()
    if args.out.exists() and not args.force:
        print(f"refusing to overwrite {args.out} - use --out or --force",
              file=sys.stderr)
        return 1
    counts = build(args.out)
    print(f"wrote {args.out}")
    for k, v in counts.items():
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
