"""The deployed board can never reach the YouTube lane (#748 review, point 6).

The lane (`youtube_lane/`) serves only on the one machine that runs it. The
board's web app reaches it through the dev server's `/yt-lane` proxy, which
exists only when `YT_LANE_URL` is set (web/vite.config.js). CLAUDE.md, the
sixth exception, says the deployed board never sets it. These tests hold that
in the files that build the deployment, so it does not rest on a Railway
setting nobody can see from the repository:

- the web image (`web/Dockerfile`) never takes `YT_LANE_URL`, as a build
  argument or an environment variable. A Docker build sees only the ARGs it
  declares, so without one `vite build` cannot read it.
- the web image's nginx config has no `/yt-lane` route.
- the backend image (the root `Dockerfile`, which runs `serve.py` and
  `judge/`) has no code that reads `YT_LANE_URL` or proxies `/yt-lane`.

If one of these has to change, the sixth exception's condition 6 changes
with it: that is a reviewed CLAUDE.md change, not an edit to this test.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

WEB_DOCKERFILE = ROOT / "web" / "Dockerfile"
WEB_NGINX = ROOT / "web" / "nginx.conf.template"


def _code_lines(path: Path) -> list[str]:
    """The file's lines without `#` comments, so a comment explaining the rule
    does not trip it."""
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        code = line.split("#", 1)[0].strip()
        if code:
            out.append(code)
    return out


def test_the_files_this_reads_exist():
    # A renamed file would turn every check below into a pass over nothing.
    assert WEB_DOCKERFILE.is_file(), WEB_DOCKERFILE
    assert WEB_NGINX.is_file(), WEB_NGINX


def test_the_web_image_never_takes_yt_lane_url():
    hits = [line for line in _code_lines(WEB_DOCKERFILE) if "YT_LANE" in line]
    assert not hits, (
        "web/Dockerfile passes YT_LANE_URL into the build, so a deployed bundle "
        f"could carry the lane proxy flag: {hits}. See CLAUDE.md, sixth exception."
    )


def test_the_web_image_has_no_yt_lane_route():
    hits = [line for line in _code_lines(WEB_NGINX)
            if re.search(r"yt[-_]?lane", line, re.IGNORECASE)]
    assert not hits, (
        f"web/nginx.conf.template routes the YouTube lane: {hits}. "
        "See CLAUDE.md, sixth exception."
    )


def test_no_backend_code_reads_yt_lane_url_or_proxies_the_lane():
    tracked = subprocess.run(
        ["git", "ls-files", "--", "judge", "serve.py"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.split()
    py = [ROOT / p for p in tracked if p.endswith(".py")]
    assert py, "git ls-files found no backend Python files; the check would pass over nothing"
    hits = [
        str(p.relative_to(ROOT))
        for p in py
        if re.search(r"YT_LANE_URL|/yt-lane", p.read_text(encoding="utf-8", errors="replace"))
    ]
    assert not hits, (
        f"backend code reads YT_LANE_URL or proxies /yt-lane: {hits}. "
        "See CLAUDE.md, sixth exception."
    )
