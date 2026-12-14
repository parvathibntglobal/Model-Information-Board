"""LANE RULE (anooj 2026-12-14): caption duplicates are flagged, never dropped."""

import importlib.util
from pathlib import Path

_PATH = Path(__file__).resolve().parents[2] / "port" / "caption_duplicates.py"
_spec = importlib.util.spec_from_file_location("caption_duplicates", _PATH)
cd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cd)

TALK = " ".join(f"word{i} and then the speaker said thing{i}" for i in range(200))
OTHER = " ".join(f"another{i} topic is discussed here by guest{i}" for i in range(200))


def test_a_clip_of_a_talk_is_contained_in_it():
    clip = " ".join(TALK.split()[300:900])
    assert cd.containment(cd.shingles(TALK), cd.shingles(clip)) > 0.95


def test_two_different_talks_share_almost_nothing():
    assert cd.containment(cd.shingles(TALK), cd.shingles(OTHER)) < 0.05


def test_the_flag_never_writes_to_the_database():
    src = _PATH.read_text(encoding="utf-8").upper()
    for verb in ("UPDATE ", "DELETE ", "INSERT "):
        assert verb not in src
