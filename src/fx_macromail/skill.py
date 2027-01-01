"""
The macroskill, printed by `--skill`: SKILL.md first, then any other files beside it, each under a divider naming it.
"""

from importlib.resources     import files
from importlib.resources.abc import Traversable


SKILL_DIR = "fx-macromail-macroskill"
LEAD_FILE = "SKILL.md"
DIVIDER   = "=" * 80


def get_skill() -> str:
    base = files(__package__).joinpath("shipped", "skills", SKILL_DIR)
    return "\n\n".join(_section(base, name) for name in _file_names(base))


def _section(base: Traversable, name: str) -> str:
    return f"{DIVIDER}\n{name}\n{DIVIDER}\n\n{base.joinpath(name).read_text(encoding='utf-8')}"


def _file_names(base: Traversable) -> list[str]:
    names = sorted(entry.name for entry in base.iterdir() if entry.is_file() and not entry.name.startswith("."))
    return sorted(names, key=lambda name: name != LEAD_FILE)
