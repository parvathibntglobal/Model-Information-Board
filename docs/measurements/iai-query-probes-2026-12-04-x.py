# ruff: noqa: E501, E402 - a measurement script; imports follow the path and .env setup.
"""The X part of iai-query-probes-2026-12-04.py, re-run reading likes the way the
harvester stores them (`XPost.engagement["score"]`): the first run read
`metrics["favorite_count"]` directly and found none on any page, while 26,133 of
the 30,033 X posts stored in the 7 days before carry a like count. Same query,
same three requests; merged into iai-query-probes-2026-12-04.out.json as `x`.
Counts only, no post text."""
import json
import statistics
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from dotenv import load_dotenv

load_dotenv(REPO / ".env")
import httpx
import yaml

from collect.adapters import x
from collect.config import settings
from collect.industry_ai import config as iai_config
from collect.industry_ai.rules import ai_terms_found
from collect.rawstore import RawStore
from collect.registry.sources import load_sources

sys.stdout.reconfigure(encoding="utf-8")
OUT = Path(__file__).with_name("iai-query-probes-2026-12-04.out.json")
cfg = iai_config.load()
RAW = yaml.safe_load((REPO / "contract" / "industry_ai.yaml").read_text(encoding="utf-8"))
OLD4 = {"ai", "chatgpt", "claude", "llm", "llms"}
xq = next(q for q in RAW["domains"]["finance"]["queries"]["x"]["search"] if q.startswith("("))
suffix = cfg.query_suffix.get("x", "")
src = next(s for s in load_sources().platforms if s.get("id") == "x")


def med(xs):
    xs = [v for v in xs if isinstance(v, (int, float))]
    return statistics.median(xs) if xs else None


res = {}
with httpx.Client(timeout=30.0) as xc:
    h = x.harvester_for_source(src, client=xc, store=RawStore(Path(settings().raw_store_path)), max_pages=1)
    print("X - query:", xq[:100], "...")
    for label, q, st in (("Latest (today)", f"{xq} {suffix}", "Latest"), ("Top", f"{xq} {suffix}", "Top"),
                         ("Latest + min_faves:20", f"{xq} {suffix} min_faves:20", "Latest")):
        run = h.search(q, search_type=st)
        likes = [(p.engagement or {}).get("score") for p in run.posts]
        views = [(p.engagement or {}).get("views") for p in run.posts]
        new_only = sum(1 for p in run.posts if (t := {s.lower() for s in ai_terms_found(p.text, cfg)}) and not (t & OLD4))
        res[label] = {"posts": len(run.posts), "with_likes": sum(1 for v in likes if v is not None),
                      "median_likes": med(likes), "median_views": med(views),
                      "with_20_likes": sum(1 for v in likes if isinstance(v, int) and v >= 20),
                      "under_20_likes": sum(1 for v in likes if isinstance(v, int) and v < 20),
                      "naming_only_new_qualifier_names": new_only, "errors": run.http_errors}
        r = res[label]
        print(f"  {label:24} posts {r['posts']:3} likes on {r['with_likes']:3} median likes {r['median_likes']} median views {r['median_views']} >=20 likes {r['with_20_likes']} <20 likes {r['under_20_likes']} only-new-names {new_only}")
d = json.loads(OUT.read_text(encoding="utf-8"))
d["x"] = {"query": xq, "suffix": suffix, "results": res, "note": "re-run reading XPost.engagement; see this script's docstring"}
OUT.write_text(json.dumps(d, indent=1, default=str), encoding="utf-8")
