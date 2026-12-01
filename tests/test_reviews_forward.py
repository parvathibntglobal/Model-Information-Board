"""AI model reviews (/reviews) was removed 2026-12-01 (anooj): every old address
forwards to the page that now shows its data (web/src/catalog/modelHome.js, run
through node as tests/js/reviews_moved.mjs) - except a metric's, which has none
and is gone (settled on Parvathi's #702 review).

What is pinned: a model goes to its /ai-models page when the catalogue lists
it, its /ai-assistants page when it is an assistant, and otherwise the picker on
it - never to a page that would answer "not found" - and when neither list can
be read it still gets the picker, which every reported model has. A job goes to
its picker page, a capability to /best-ai-model/capability/<slug>, a metric is
not found (410 from the server), the rest goes to the Models hub. The server's
rules (web/nginx.conf.template) say the same.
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


def test_sections_go_to_the_picker_and_a_metric_is_gone(out):
    """Settled on #702's review (2026-12-01): a capability keeps a page of its
    own; a metric's page has no successor and is gone (None: the app shows
    not-found, the server answers 410), never 251 addresses folded into one."""
    assert out["jobs"] == out["capabilities"] == "/best-ai-model"
    assert out["job"] == "/best-ai-model/coding-agent"
    assert out["capability"] == "/best-ai-model/capability/tool-use"
    assert out["metrics"] is None and out["metric"] is None
    assert out["oldTab"] == "/best-ai-model/code-review"


def test_everything_else_goes_to_the_hub(out):
    assert out["hub"] == out["models"] == out["unknown"] == "/ai-models"


def test_the_server_moves_the_same_addresses_for_good(out):
    """nginx 301s every /reviews address to the same page the app sends it to.
    One model's goes to /ai-models/<id> (Parvathi, #702 review): 124 of the 144
    indexed ones have that page, and it moves the other 20 on itself
    (catalog/ModelPage.jsx AbsentModel). A metric's answers 410 Gone."""
    conf = (ROOT / "web" / "nginx.conf.template").read_text(encoding="utf-8")
    rules = dict(re.findall(r"location ~ \^(/reviews[^ ]*)\s+\{ return (?:301 )?([^;]+); \}", conf))
    assert rules == {
        "/reviews(/models)?$": out["hub"],
        "/reviews/models/(.+)$": "/ai-models/$1",
        "/reviews/jobs$": out["jobs"],
        "/reviews/jobs/(.+)$": "/best-ai-model/$1",
        "/reviews/capabilities$": out["capabilities"],
        "/reviews/capabilities/(.+)$": "/best-ai-model/capability/$1",
        "/reviews/metrics(/.*)?$": "410",
    }


def test_a_model_the_catalogue_does_not_list_moves_on_from_its_page():
    """The server cannot read the catalogue, so /ai-models/<id> itself forwards
    an unlisted model to its assistant page or the picker, and is not-found
    only when neither has it."""
    page = (ROOT / "web" / "src" / "catalog" / "ModelPage.jsx").read_text(encoding="utf-8")
    absent = page.split("function AbsentModel")[1].split("\nexport default function")[0]
    assert "/ai-assistants/" in absent and "/best-ai-model?model=" in absent
    assert '<NotFound what="model"' in absent
    assert "if (state.absent) return <AbsentModel id={id} />" in page
