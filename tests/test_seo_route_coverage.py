"""Every public page is listed for search engines, or held out with a reason.

WHY (site review phase 5, 2026-12-17; docs/proposals/site-review-phase-5.md).
An open build saves only the pages it lists - `STRUCTURAL_PATHS` in
web/seo-build.js (held equal to `always` in contract/indexing.yaml) and the
page kinds judge/seo.py lists - and every other public page is `noindex`
(web/src/seo/pages.js `noindexFor`). So a new public page is left out of
search by DEFAULT, with nothing anywhere saying so. By 2026-12-17 six public
pages were held that way; each page's head carried the reason, and no list did.

This test makes leaving a page out a written decision. Every public route in
web/src/App.jsx must be one of:

  listed       its address in STRUCTURAL_PATHS, or its pages a kind judge/seo.py
               lists (`BY_KIND`)
  held         named in `HELD` with the reason, as the page's own head gives it

Signed-in routes (`<Require`), redirects and the not-found page are skipped;
so is anything under web/seo-build.js `PRIVATE_PATHS`. Adding a page to `HELD`
is a decision too: say why in the reason, in words a reviewer can check.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "web" / "src" / "App.jsx"
SEO_BUILD = ROOT / "web" / "seo-build.js"
SEO_PY = ROOT / "judge" / "seo.py"

#: A route whose pages judge/seo.py lists, and the page kind that lists them.
BY_KIND = {
    "/blogs/*": "blog_post",
    "/glossary/*": "glossary_term",
    "/ai-models/*": "model",
    "/best-ai-model/:job": "section",
    "/best-ai-model/capability/:capability": "section",
    "/alternatives/:model": "model",
    "/compare/:pair": "compare_pair",
    # Site review phase 5 (decided on #798, 2026-12-17):
    "/ai-assistants/*": "assistant",
    "/ai-news/reports/:slug": "analysis_report",
}

#: Public routes held out of search on purpose, with the reason (2026-12-17,
#: from each page's head in web/src/seo/pages.js, and #798's decisions).
HELD = {
    "/ai-news/:key": "a story lives at most `stories.max_days` (30), so its address "
                     "would leave search within a month (#798)",
    "/ai-community": "head: noindex until that is decided (asked again on the PR adding this)",
    "/ai-community/:key": "a term's view of /ai-community, held with it",
    "/ai-benchmarks": "head: the sources' terms are not yet checked for a listed page",
    "/ai-benchmarks/*": "a model's benchmark view, held with the hub for the same reason",
    "/evidence": "head: always noindex while the evidence feed is proposed (#558)",
    "/evidence/*": "a model's feed, noindex for the same reason",
    # 2026-12-21 (#817 review): held until launch, and out of `always` after it
    # too, like /ai-community. Launched 2026-12-22 (PROPOSED): still noindex.
    "/ai-discussions": "head: noindex, out of `always` like /ai-community: whether a "
                       "page of third-party embeds belongs in search is decided separately",
    # Writing handover item 23 (anooj, 2026-12-22): asked on the PR adding them.
    "/claude-code-for-teams": "head: noindex until whether a page about the company's "
                              "product belongs in search is decided",
    "/codex-for-teams": "head: noindex, held with /claude-code-for-teams",
}

_SKIP_ELEMENT = re.compile(r"<Require\b|<MovedTo\b|<Navigate\b|Moved\s*/>")


def _routes() -> list[tuple[str, str]]:
    src = APP.read_text(encoding="utf-8")
    return re.findall(r'<Route\s+path="([^"]+)"\s+element=\{(.*?)\}\s*/>', src)


def _js_list(name: str) -> set[str]:
    src = SEO_BUILD.read_text(encoding="utf-8")
    block = src.split(f"export const {name} = [", 1)[1].split("]", 1)[0]
    return set(re.findall(r"'([^']+)'", block))


def _public_routes() -> list[str]:
    private = _js_list("PRIVATE_PATHS")
    out = []
    for path, element in _routes():
        if path == "*" or _SKIP_ELEMENT.search(element):
            continue
        if any(path == p or path.startswith(f"{p}/") for p in private):
            continue
        out.append(path)
    return out


def _needs() -> list[str]:
    """Each public route as the addresses it serves: `/x/*` is the page `/x`
    and the pages under it, which are decided separately."""
    out = []
    for path in _public_routes():
        if path.endswith("/*"):
            out.append(path[:-2])
        out.append(path)
    return out


def test_the_route_reader_finds_the_routes_it_must():
    """A reader that finds nothing would pass everything (rule 12): check it
    sees a listed page, a held page and a signed-in page it must skip."""
    public = _public_routes()
    assert "/" in public and "/ai-news" in public and "/blogs/*" in public
    assert "/admin" not in public and "/ai-model-finder" not in public  # signed-in, redirect
    assert len(public) >= 20


def test_every_public_page_is_listed_or_held_with_a_reason():
    structural = _js_list("STRUCTURAL_PATHS")
    missing = []
    for need in _needs():
        if need in structural or need in BY_KIND or need in HELD:
            continue
        missing.append(need)
    assert not missing, (
        f"public pages on no search list and not held with a reason: {missing}. "
        "Add each to STRUCTURAL_PATHS and contract/indexing.yaml `always` (a "
        "contract change), list it in judge/seo.py, or name it in HELD with why."
    )


def test_a_listed_kind_exists_and_no_page_is_both_listed_and_held():
    seo_src = SEO_PY.read_text(encoding="utf-8")
    for route, kind in BY_KIND.items():
        assert f'"kind": "{kind}"' in seo_src, f"{route}: judge/seo.py lists no kind {kind!r}"
    structural = _js_list("STRUCTURAL_PATHS")
    assert not (set(HELD) & (structural | set(BY_KIND))), "a page cannot be listed and held"


def test_no_held_or_listed_route_is_stale():
    """A route that left App.jsx leaves these lists too, or they stop meaning
    anything."""
    needs = set(_needs())
    stale = sorted(r for r in (*HELD, *BY_KIND) if r not in needs)
    assert not stale, f"no longer a public route in App.jsx: {stale}"
