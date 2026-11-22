"""Loads prompt text from agent/prompts/<name>.md so prompts live in files, not in code."""

import re
from pathlib import Path

PROMPT_DIR = Path(__file__).resolve().parent / "prompts"
_NAME_RE = re.compile(r"^[a-z0-9_]+$")


def load_prompt(name: str) -> str:
    """Return the text of agent/prompts/<name>.md. Names look like 'jd_analyzer_v1'."""
    if not _NAME_RE.match(name):
        raise ValueError(f"Invalid prompt name '{name}'. Use lowercase letters, digits, _.")
    path = PROMPT_DIR / f"{name}.md"
    if not path.is_file():
        raise FileNotFoundError(f"Prompt file not found: {path}")
    return path.read_text(encoding="utf-8").strip()