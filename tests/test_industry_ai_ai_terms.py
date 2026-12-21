"""The AI term list and the matcher that reads it (768 terms on 2026-11-27, 528 after
the iai-14 re-cut, 679 with the iai-22 refresh of 2026-12-21, 674 in iai-23 when
the reversed model names moved to code).

Pins:
  * every AI term matches a sentence that names it, so no term is dead on arrival
    (a term ending in ".ai" would be: `global_exclude_phrases` removes ".ai" first);
  * no two terms differ only in case (the matcher folds case, so one is redundant);
  * the first-word pre-filter in `ai_terms_found` gives the same terms, in the same
    order, as asking every term, on strings built to break it;
  * the eight terms dropped after the 2026-11-27 hand-check stay out, and words that
    were judged too ambiguous to add do not match on their own.
The list's sources and method: docs/measurements/ai-terms-2026-11-27.md.
"""

from __future__ import annotations

import pytest

from collect.industry_ai import config as iai_config
from collect.industry_ai.rules import ai_terms_found, has_term, remove


@pytest.fixture(scope="module")
def cfg():
    return iai_config.load()


def _every_term(text: str, cfg) -> list[str]:
    """The answer without the pre-filter: every term asked, in list order."""
    clean = remove(text, cfg.global_exclude)
    return [t for t in cfg.all_ai_terms if has_term(clean, t)]


def test_every_ai_term_matches_a_sentence_naming_it(cfg):
    dead = [t for t in cfg.ai_terms
            if t not in ai_terms_found(f"Yesterday I tried {t} for work.", cfg)]
    assert dead == [], f"AI terms that cannot match a sentence naming them: {dead}"


def test_no_ai_term_ends_in_dot_ai(cfg):
    assert [t for t in cfg.ai_terms if t.lower().endswith(".ai")] == []


def test_no_two_ai_terms_differ_only_in_case(cfg):
    seen: dict[str, str] = {}
    dupes = []
    for t in cfg.ai_terms:
        k = t.lower()
        if k in seen:
            dupes.append((seen[k], t))
        seen[k] = t
    assert dupes == []


TRICKY = [
    "",
    "   ",
    "C++ and C# are not AI, but GPT-4o is.",
    "pip install huggingface_hub then push to the Hugging Face Hub",
    "HUGGINGFACE-HUB, hugging face hub, Hugging-Face_Hub",
    "DALL·E Mini made this; dall·e mini too",
    "Humanity’s Last Exam and Humanity's Last Exam",
    "Flux.1 Kontext vs flux.1-kontext",
    "We fine-tuned with QLoRA, scored on GSM8K and gsm8k, traced in LangSmith.",
    "scikit-learn / scikit_learn / scikit learn",
    "My site is evolving.ai and the file is logo.ai",
    "Group Relative Policy Optimization (GRPO) beat PPO",
    "k-means, K-Means clustering and KNN",
    "été Stable Diffusion über ChatGPT — 人工智能 AI",
    "_LangChain_ and __Ollama__ and #Claude and @OpenAI",
    "x" * 500 + " ai " + "y" * 500,
]


@pytest.mark.parametrize("text", TRICKY)
def test_prefilter_gives_the_same_terms_as_asking_every_term(text, cfg):
    assert ai_terms_found(text, cfg) == _every_term(text, cfg)


def test_prefilter_matches_every_term_in_every_spelling(cfg):
    """Each term upper-cased, lower-cased and with its spaces as hyphens, in one text
    per group of 25 so terms sit beside each other as they do in a post."""
    terms = list(cfg.ai_terms)
    for i in range(0, len(terms), 25):
        group = terms[i:i + 25]
        for spell in (str.upper, str.lower, lambda t: t.replace(" ", "-")):
            text = " , ".join(spell(t) for t in group)
            assert ai_terms_found(text, cfg) == _every_term(text, cfg), group


DROPPED_AFTER_CHECK = ["Make-A-Video", "active learning", "evals", "synthetic data",
                       "cross-validation", "pre-training", "Pretraining", "Agent Skills"]


def test_terms_dropped_after_the_hand_check_stay_out(cfg):
    listed = {t.lower() for t in cfg.ai_terms}
    assert [t for t in DROPPED_AFTER_CHECK if t.lower() in listed] == []


#: Read on 2026-12-21 and left out of iai-22 (docs/measurements/ai-terms-2026-12-21.md):
#: each has an everyday, trade or name sense in the stored posts.
LEFT_OUT_2026_12_21 = ["n8n", "quantization", "quantized", "deep research", "sycophancy",
                       "function calling", "structured outputs", "long-horizon", "Inkling",
                       "Tinker", "Thinking Machines", "Aider", "Trae", "Letta", "Mercor",
                       "HBM", "Opus", "Astra", "Fable", "Sol", "Muse", "Genie", "AIs",
                       "Astra 5"]


def test_terms_left_out_after_the_2026_12_21_read_stay_out(cfg):
    listed = {t.lower() for t in cfg.ai_terms}
    assert [t for t in LEFT_OUT_2026_12_21 if t.lower() in listed] == []


def test_a_term_does_not_match_its_plural():
    """`term_pattern` wants a non-word character after the term, so a plural is a
    different word and needs its own entry (the iai-21 comment said otherwise)."""
    assert not has_term("AIs are everywhere", "ai")
    assert not has_term("two AI agents", "AI agent")
    assert has_term("two AI agents", "AI agents")


REGISTRY = ["Claude Opus 5.5", "GPT-6.3 Astra Pro", "Claude Opus 5", "Muse Glimmer 30B",
            "Gemini 4 Neon", "GPT-5.1-Codex", "Claude Haiku 4.5"]


def test_registry_names_gain_their_brandless_forms(cfg):
    """iai-23: "Opus 5.5" and "6.3 Astra" for the registry's "Claude Opus 5.5" and
    "GPT-6.3 Astra Pro"; a whole-number version gives no reversed form ("5 Opus");
    an unlisted family (Neon) and a size ("30B") give nothing; a form the contract
    lists already ("Opus 5") is not repeated."""
    terms = cfg.registry_terms(REGISTRY)
    assert terms[:len(REGISTRY)] == tuple(REGISTRY)
    assert terms[len(REGISTRY):] == (
        "Opus 5.5", "5.5 Opus", "Astra 6.3", "6.3 Astra", "Haiku 4.5", "4.5 Haiku")


def test_a_name_with_two_numbers_or_two_families_gives_no_form():
    fams = ("Opus", "Sol")
    assert iai_config.brandless_names(["Opus 4.5 0905"], fams) == []
    assert iai_config.brandless_names(["Opus 4.5 2B"], fams) == ["Opus 4.5", "4.5 Opus"]
    assert iai_config.brandless_names(["Opus Sol 5.5"], fams) == []
    assert iai_config.brandless_names(["GPT-6.2 Sol"], fams) == ["Sol 6.2", "6.2 Sol"]
    assert iai_config.brandless_names(["Claude opus 5"], fams) == ["Opus 5"]


def test_the_derived_forms_match_through_the_first_word_prefilter(cfg):
    import dataclasses
    c = dataclasses.replace(cfg, extra_ai_terms=cfg.registry_terms(REGISTRY))
    text = "The 6.3 Astra Pro run beat 5.5 opus; nothing else named"
    found = ai_terms_found(text, c)
    assert "6.3 Astra" in found and "5.5 Opus" in found
    assert found == _every_term(text, c)


def test_registry_names_is_required_and_checked():
    import yaml

    from collect.industry_ai.config import CONTRACT, IndustryAIConfigError, parse

    raw = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    cases = ((None, "registry_names"),
             ({"brandless_families": ["Opus 5"]}, "single words"),
             ({"brandless_families": ["Opus", "opus"]}, "twice"),
             ({"brandless_families": ["Opus"], "extra": 1}, "extra"))
    for bad, msg in cases:
        r = dict(raw)
        if bad is None:
            del r["registry_names"]
        else:
            r["registry_names"] = bad
        with pytest.raises(IndustryAIConfigError, match=msg):
            parse(r)


@pytest.mark.parametrize("text", [
    "Opus 5.5 refused it; Astra 6.3 did not; Fable 5.2 too.",
    "Sol 6.2 high, Sonnet 5.5 and Haiku 5.5 with subagents and an AGENTS.md file.",
    "What do you use A.I. for? And A.I without the last dot.",
])
def test_brandless_model_names_and_the_dotted_spelling_name_an_ai_term(text, cfg):
    assert ai_terms_found(text, cfg) != []


@pytest.mark.parametrize("text", [
    "Students sit their evals next week, then active learning in class.",
    "Algebraic quantization of gravity; deep research before buying an Opel Astra 5-door.",
    "Our legal aider had an inkling to tinker with the n8n workflows and the Opus codec.",
    "I want to make a video of the bolt and the cursor on my whisper-quiet fan.",
    "Pre-training camp starts Monday; the agent skills course is for insurance agents.",
    "We used synthetic data fixtures and cross-validation of the invoices.",
])
def test_words_judged_too_ambiguous_name_no_ai_term(text, cfg):
    assert ai_terms_found(text, cfg) == []
