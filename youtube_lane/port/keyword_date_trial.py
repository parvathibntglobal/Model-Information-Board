"""Try YT-API /search's date options on a few keywords; store nothing in the DB.

    .venv/Scripts/python.exe port/keyword_date_trial.py "kw1" "kw2" ...

Ours (anooj 2026-12-11: "try the date filter with some keywords"). The team
sends type=video&sort_by=relevance and no date option; with the 60-day rule,
40 of 48 results in the saved replies of 2026-12-11 were dropped. Each keyword
is sent through the team's RapidAPISearchClient with:

    month    upload_date=month, sort_by=relevance
    newest   sort_by=date (no date option; the API's sort values are
             relevance, rating, date, views, popularity)
    team     the team's own parameters

A reply already in logs/rapid_search/<today>.jsonl for exactly the same
parameters is reused instead of calling again. A 200 whose body is
{"error": ...} is a failure here (the team's client reports it as ok).

Each result is passed through lane_rules.fresh_search_items. The replies go to
var/keyword_date_trial/<stamp>.json. Prints no key.
"""

import json
import os
import sys
from datetime import UTC, datetime

sys.path.insert(0, os.getcwd())
sys.stdout.reconfigure(encoding="utf-8")
from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(os.getcwd(), ".env"))

from src.agents.lane_rules import fresh_search_items  # noqa: E402
from src.services.rapidapi_search_client import RapidAPISearchClient  # noqa: E402
from src.storage import PostgresStorage  # noqa: E402

VARIANTS = {
    "month": {"upload_date": "month"},
    "newest": {"sort_by": "date"},
    "team": {},
}


class _Client(RapidAPISearchClient):
    extra: dict = {}

    def _params(self, keyword, *, continuation=None):
        p = super()._params(keyword, continuation=continuation)
        p.update(self.extra)
        return p


def _videos(body):
    out = []
    for it in (body or {}).get("data") or []:
        if isinstance(it, dict) and (it.get("type") or "").lower() == "video" and it.get("videoId"):
            out.append(
                {
                    k: it.get(k)
                    for k in ("videoId", "title", "channelTitle", "publishedTimeText", "lengthText")
                }
            )
    return out


def _key(params):
    return json.dumps(params, sort_keys=True)


def _saved_replies():
    """{params as sorted JSON: body} for today's successful search replies."""
    path = os.path.join("logs", "rapid_search", datetime.now(UTC).strftime("%Y-%m-%d") + ".jsonl")
    saved, last_params = {}, {}
    if not os.path.exists(path):
        return saved
    with open(path, encoding="utf-8") as log_file:
        log_lines = log_file.readlines()
    for line in log_lines:
        o = json.loads(line)
        kw = o.get("keyword")
        if o.get("event") == "request" and isinstance(o.get("params"), dict):
            last_params[kw] = o["params"]
        elif o.get("event") == "response" and o.get("bodyPreview") and kw in last_params:
            try:
                body = json.loads(o["bodyPreview"])
            except ValueError:
                continue
            if isinstance(body, dict) and "error" not in body:
                saved.setdefault(_key(last_params[kw]), body)
    return saved


def main():
    keywords = sys.argv[1:]
    client = _Client()
    if not client.api_key:
        sys.exit("no RapidAPI key found; nothing sent")
    parse = PostgresStorage._parse_relative_time
    report = {"stamp": datetime.now().strftime("%Y%m%dT%H%M%S"), "keywords": {}}
    calls = 0
    saved = _saved_replies()
    for kw in keywords:
        report["keywords"][kw] = {}
        for name, extra in VARIANTS.items():
            client.extra = extra
            body = saved.get(_key(client._params(kw)))
            source = "saved reply"
            if body is None:
                res = client.search(kw)
                calls += 1
                source = "called"
                body = res.get("data") if res.get("ok") else None
                if not isinstance(body, dict) or "error" in body:
                    err = (body or {}).get("error") if isinstance(body, dict) else res.get("error")
                    report["keywords"][kw][name] = {"params": extra, "error": str(err)[:200]}
                    print(f"{kw!r} {name}: FAILED {res.get('status_code')} {str(err)[:120]}")
                    continue
            vids = _videos(body)
            kept, too_old, undated = fresh_search_items(vids, parse)
            report["keywords"][kw][name] = {
                "source": source,
                "params": extra,
                "videos": vids,
                "kept": len(kept),
                "too_old": too_old,
                "undated": undated,
            }
            print(
                f"{kw!r} {name:6} ({source}): {len(vids)} videos, kept {len(kept)}, "
                f"too old {too_old}, undated {undated}"
            )
    os.makedirs(os.path.join("var", "keyword_date_trial"), exist_ok=True)
    path = os.path.join("var", "keyword_date_trial", report["stamp"] + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1, ensure_ascii=False)
    print(f"API calls: {calls}; written: {path}")


if __name__ == "__main__":
    main()
