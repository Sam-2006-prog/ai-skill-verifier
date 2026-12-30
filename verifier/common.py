"""Shared data loading and helpers."""
import json
import re
from pathlib import Path

BASE = Path(__file__).parent
_d = json.loads((BASE / "data" / "skills_roles.json").read_text(encoding="utf-8"))
SKILLS, ROLES = _d["skills"], _d["roles"]
PROJECTS = json.loads((BASE / "data" / "projects.json").read_text(encoding="utf-8"))


def has(word, text):
    """True if `word` appears as a whole word/phrase in `text` (case-insensitive)."""
    return re.search(r"(?<![a-z0-9])" + re.escape(word.lower()) + r"(?![a-z0-9])", text.lower()) is not None
