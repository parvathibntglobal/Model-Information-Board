"""Keyword mining with Claude Code as the model, by hand. OURS.

    .venv/Scripts/python.exe port/keyword_mining_by_hand.py export [--ner]
    # Claude Code reads var/keyword_mining/<id>.prompt.txt and writes
    # var/keyword_mining/<id>.reply.txt (one line, as the prompt asks)
    .venv/Scripts/python.exe port/keyword_mining_by_hand.py ingest [--ner]
    .venv/Scripts/python.exe port/keyword_mining_by_hand.py status

anooj, 2026-12-11: "for now lets do keyword minning by claude code". The
team's daily job (src/jobs/keyword_performance_cron.py,
run_keyword_mining_daily) sends up to 100 titles to OpenRouter
(google/gemini-2.5-flash by default) with prompts/keyword_generation_prompt.txt.
This tool runs THAT job, unchanged, twice, and replaces only the one function
that calls the model:

- export: the prompt the team's code builds is written to
  <id>.prompt.txt (id = first 12 hex of its SHA-256) instead of being sent,
  and None is returned, which the team's code treats as "LLM unavailable":
  it inserts nothing.
- ingest: the same job runs again; a prompt whose <id>.reply.txt exists is
  answered from that file, parsed with the team's own parsing (copied below
  from _llm_generate_keywords_from_titles / _llm_filter_ner_entities), and
  the team's code then filters against relevance_keywords and inserts into
  candidate_keywords exactly as after a model call. A prompt with no reply
  (or one whose titles changed since export, so its id changed) is answered
  None again and listed.

--ner does the same for the weekly NER step (mine_ner_candidates, prompt
prompts/ner_entity_filter_prompt.txt) instead of the daily job.

No model is called and nothing is spent, so no llm_usage_log row is written.
The prompt and reply files stay in var/keyword_mining/ (gitignored) as the
record of what was asked and answered. The scheduled keyword_mining job is
untouched: with no OPENROUTER_API_KEY it skips as the team's code does.
"""

import datetime
import hashlib
import json
import os
import pathlib
import sys

sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv  # noqa: E402

load_dotenv()

import src.jobs.keyword_performance_cron as kpc  # noqa: E402

PACK = pathlib.Path("var/keyword_mining")
MODE = sys.argv[1] if len(sys.argv) > 1 else "status"
NER = "--ner" in sys.argv
asked = []


def _prompt_id(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:12]


def _answer(step: str, prompt: str, n_inputs: int, min_len: int):
    pid = _prompt_id(prompt)
    p_file, r_file = PACK / f"{pid}.prompt.txt", PACK / f"{pid}.reply.txt"
    if MODE == "export":
        PACK.mkdir(parents=True, exist_ok=True)
        p_file.write_text(prompt, encoding="utf-8")
        (PACK / f"{pid}.meta.json").write_text(
            json.dumps(
                {
                    "step": step,
                    "inputs": n_inputs,
                    "exported_at": datetime.datetime.now(datetime.UTC).isoformat(),
                }
            ),
            encoding="utf-8",
        )
        asked.append((pid, step, n_inputs, "exported"))
        return None
    if not r_file.exists():
        asked.append(
            (pid, step, n_inputs, "NO REPLY: not answered, or the inputs changed since export")
        )
        return None
    # The team's parsing, unchanged in effect:
    content = r_file.read_text(encoding="utf-8").strip().lower()
    if content == "none":
        asked.append((pid, step, n_inputs, "reply: none"))
        return []
    out = [kw.strip() for kw in content.split(",") if kw.strip() and len(kw.strip()) >= min_len]
    asked.append((pid, step, n_inputs, f"reply: {len(out)} items"))
    return out


def _titles_by_hand(topic_titles):
    """Stands in for kpc._llm_generate_keywords_from_titles."""
    if not topic_titles:
        return []
    prompt = kpc._load_keyword_generation_prompt().replace(
        "{titles}", "\n".join(f"- {t}" for t in topic_titles)
    )
    return _answer("generate_keywords", prompt, len(topic_titles), 3)


def _ner_by_hand(entities):
    """Stands in for kpc._llm_filter_ner_entities."""
    if not entities:
        return []
    prompt = kpc._load_ner_filter_prompt().replace(
        "{entities}", "\n".join(f"- {e}" for e in entities)
    )
    return _answer("filter_ner_entities", prompt, len(entities), 2)


if MODE == "status":
    for meta in sorted(PACK.glob("*.meta.json")) if PACK.exists() else []:
        pid = meta.name.split(".")[0]
        m = json.loads(meta.read_text(encoding="utf-8"))
        has = (PACK / f"{pid}.reply.txt").exists()
        print(
            pid,
            m["step"],
            f"{m['inputs']} inputs",
            m["exported_at"][:16],
            "reply" if has else "NO reply",
        )
    sys.exit(0)
if MODE not in {"export", "ingest"}:
    sys.exit("usage: keyword_mining_by_hand.py export|ingest|status [--ner]")

kpc._llm_generate_keywords_from_titles = _titles_by_hand
kpc._llm_filter_ner_entities = _ner_by_hand
result = kpc.mine_ner_candidates() if NER else kpc.run_keyword_mining_daily()
print("team job result:", json.dumps(result, default=str))
for pid, step, n, what in asked:
    print(f"  {pid}  {step}  {n} inputs  {what}")
if MODE == "export" and asked:
    print(f"Answer each {PACK}/<id>.prompt.txt in {PACK}/<id>.reply.txt, then run ingest.")
if not asked:
    print("No prompt was built: the job found no inputs (see the team job result above).")
