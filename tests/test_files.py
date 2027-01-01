"""
The file primitives: what is a message, writing a new file whole, and replacing one whole.
"""

import os

from pathlib import Path

import pytest

from fx_macromail.files import is_message, link_new, replace_whole


class TestIsMessage:
    def test_only_a_visible_md_file_is_a_message(self, tmp_path: Path) -> None:
        (tmp_path / "a.md").write_text("", encoding="utf-8")
        (tmp_path / ".a.md").write_text("", encoding="utf-8")
        (tmp_path / "a.txt").write_text("", encoding="utf-8")
        (tmp_path / "d.md").mkdir()
        (tmp_path / "l.md").symlink_to(tmp_path / "a.md")

        with os.scandir(tmp_path) as entries:
            assert sorted(entry.name for entry in entries if is_message(entry)) == ["a.md"]


class TestLinkNew:
    def test_it_writes_the_file_and_leaves_no_part_file(self, tmp_path: Path) -> None:
        link_new(b"hello", tmp_path / "a")

        assert (tmp_path / "a").read_bytes() == b"hello"
        assert os.listdir(tmp_path) == ["a"]

    def test_it_never_overwrites(self, tmp_path: Path) -> None:
        (tmp_path / "a").write_bytes(b"old")

        with pytest.raises(FileExistsError):
            link_new(b"new", tmp_path / "a")

        assert (tmp_path / "a").read_bytes() == b"old"
        assert os.listdir(tmp_path) == ["a"]


class TestReplaceWhole:
    def test_it_replaces_the_file_and_leaves_no_part_file(self, tmp_path: Path) -> None:
        (tmp_path / "a").write_bytes(b"old")

        replace_whole(b"new", tmp_path / "a")

        assert (tmp_path / "a").read_bytes() == b"new"
        assert os.listdir(tmp_path) == ["a"]

    def test_a_failed_write_leaves_no_part_file(self, tmp_path: Path) -> None:
        (tmp_path / "a").mkdir()
        (tmp_path / "a" / "x").write_bytes(b"")

        with pytest.raises(OSError):
            replace_whole(b"new", tmp_path / "a")

        assert os.listdir(tmp_path) == ["a"]
