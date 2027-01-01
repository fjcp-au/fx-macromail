"""
The identity file: finding it walking up, as git finds `.git`, and writing a new one whole.
"""

from pathlib import Path

import pytest

from fx_macromail.identity import IDENTITY_NAME, Identity, find


def write_identity(folder: Path, address: str = "a") -> Path:
    Identity(path := folder / IDENTITY_NAME, address).write_new()
    return path


class TestFind:
    def test_the_nearest_one_above_wins(self, tmp_path: Path) -> None:
        write_identity(tmp_path, "outer")
        (inner := tmp_path / "x").mkdir()
        nearest = write_identity(inner, "inner")
        (deep := inner / "y" / "z").mkdir(parents=True)

        assert find(deep) == nearest

    def test_a_link_or_a_folder_is_passed_over(self, tmp_path: Path) -> None:
        outer = write_identity(tmp_path)
        (inner := tmp_path / "x").mkdir()
        (inner / IDENTITY_NAME).symlink_to(outer)
        (deeper := inner / "y").mkdir()
        (deeper / IDENTITY_NAME).mkdir()

        assert find(deeper / IDENTITY_NAME) == outer

    def test_none_found_is_none(self, tmp_path: Path) -> None:
        assert find(tmp_path) is None


class TestLocate:
    def test_the_option_wins_over_the_walk(self, tmp_path: Path) -> None:
        write_identity(tmp_path, "walked")
        (other := tmp_path / "other").mkdir()
        named = write_identity(other, "named")

        assert Identity.locate(named, tmp_path) == Identity(named, "named")

    def test_the_walk_is_used_without_the_option(self, tmp_path: Path) -> None:
        path = write_identity(tmp_path, "walked")
        assert Identity.locate(None, tmp_path) == Identity(path, "walked")

    def test_none_found_is_none(self, tmp_path: Path) -> None:
        assert Identity.locate(None, tmp_path) is None


class TestWriteNew:
    def test_it_keeps_the_post_office(self, tmp_path: Path) -> None:
        Identity(path := tmp_path / IDENTITY_NAME, "a", Path("/po")).write_new()
        assert Identity.from_path(path).post_office == Path("/po")

    def test_it_never_replaces_one(self, tmp_path: Path) -> None:
        path = write_identity(tmp_path, "first")

        with pytest.raises(FileExistsError):
            write_identity(tmp_path, "second")

        assert Identity.from_path(path).address == "first"
