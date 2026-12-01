"""AI model reviews (/reviews) was removed 2026-12-01 (anooj): every old address
forwards to the page that now shows its data, never a not-found page
(web/src/catalog/modelHome.js, run through node as tests/js/reviews_moved.mjs).

What is pinned: a model goes to its /ai-models page when the catalogue lists
it, its /ai-assistants page when it is an assistant, and otherwise the picker on
it - never to a page that would answer "not found" - and when neither list can
be read it still gets the picker, which every reported model has. Jobs and
capabilities go to the picker, metrics to the benchmarks page, the rest to the
Models hub. The server's 301s (web/nginx.conf.template) say the same for every
address it can decide without the catalogue.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "tests" / "js" / "reviews_moved.mjs"


@pytest.fixture(scope="module")
def out() -> dict:
    node = shutil.which("node")
    if node is None:
        # NOT A SKIP, as in test_seo_head_text: CI runs node.
        pytest.fail("node is required to run web/src/catalog/modelHome.js")
    run = subprocess.run([node, str(PROBE)], capture_output=True, text=True, encoding="utf-8",
                         cwd=ROOT, check=False)
    if run.returncode != 0:
        pytest.fail(f"reviews_moved.mjs failed:\n{run.stderr}")
    return json.loads(run.stdout)


def test_a_model_goes_to_the_page_it_has(out):
    assert out["listed"] == "/ai-models/openai/gpt-6-sol"
    assert out["assistant"] == "/ai-assistants/anthropic/claude-code"
    assert out["unlisted"] == "/best-ai-model?model=qwen%2Fqwen3.8-max"


def test_an_unread_catalogue_still_lands_on_a_page(out):
    """Rule 12: the fallback must not be a guess that 404s - the picker reads
    every reported model, whatever the catalogue says."""
    assert out["unreadCatalogue"] == "/best-ai-model?model=openai%2Fgpt-6-sol"


def test_sections_go_to_the_picker_and_benchmarks(out):
    assert out["jobs"] == out["capabilities"] == "/best-ai-model"
    assert out["job"] == "/best-ai-model/coding-agent"
    assert out["capability"] == "/best-ai-model?capability=tool-use"
    assert out["metrics"] == out["metric"] == "/ai-benchmarks"
    assert out["oldTab"] == "/best-ai-model/code-review"


def test_everything_else_goes_to_the_hub(out):
    assert out["hub"] == out["models"] == out["unknown"] == "/ai-models"


def test_the_server_moves_the_same_addresses_for_good(out):
    """nginx 301s every /reviews address it can decide without the catalogue,
    to the same page the app sends it to."""
    conf = (ROOT / "web" / "nginx.conf.template").read_text(encoding="utf-8")
    rules = dict(re.findall(r"location ~ \^(/reviews[^ ]*)\s+\{ return 301 ([^;]+); \}", conf))
    assert rules == {
        "/reviews(/models)?$": out["hub"],
        "/reviews/jobs$": out["jobs"],
        "/reviews/jobs/(.+)$": "/best-ai-model/$1",
        "/reviews/capabilities$": out["capabilities"],
        "/reviews/capabilities/(.+)$": "/best-ai-model?capability=$1",
        "/reviews/metrics(/.*)?$": out["metrics"],
    }
