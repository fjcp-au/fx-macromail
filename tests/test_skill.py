"""
The macroskill `--skill` prints: SKILL.md first, then the other files, each under a divider.
"""

from pathlib import Path

from fx_macromail.skill     import DIVIDER, _file_names, _section, get_skill
from fx_macromail.templates import shipped


def test_the_skill_is_the_shipped_macroskill_under_its_divider() -> None:
    skill = get_skill()

    assert skill == f"{DIVIDER}\nSKILL.md\n{DIVIDER}\n\n" + shipped("skills", "fx-macromail-macroskill", "SKILL.md")
    assert "name:        fx-macromail-macroskill" in skill


def test_skill_md_comes_first_and_hidden_files_are_left_out(tmp_path: Path) -> None:
    for name in ("reference.md", "SKILL.md", "another.md", ".DS_Store"):
        (tmp_path / name).write_text(f"{name} text\n", encoding="utf-8")

    (tmp_path / "folder").mkdir()

    assert _file_names(tmp_path) == ["SKILL.md", "another.md", "reference.md"]
    assert _section(tmp_path, "another.md") == f"{DIVIDER}\nanother.md\n{DIVIDER}\n\nanother.md text\n"
