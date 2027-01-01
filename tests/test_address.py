"""
Addresses: which are valid, the folder each names, and matching.
"""

from pathlib import Path

import pytest

from fx_macromail.address import AddressError, folder, from_folder, matches, validate


class TestValidate:
    @pytest.mark.parametrize("text", ["miha", "fx-agents/arch/tech-lead", "0/a-1", "a--b"])
    def test_lowercase_letters_digits_and_hyphens_are_valid(self, text: str) -> None:
        assert validate(text) == text

    @pytest.mark.parametrize("text", ["", "Arch", "-a", "a/", "/a", "a//b", "a/../b", "a.b", "a b", "a_b", "é"])
    def test_anything_else_is_refused(self, text: str) -> None:
        with pytest.raises(AddressError, match="not a valid address"):
            validate(text)

    @pytest.mark.parametrize("part", ["inbox", "sent", "archive"])
    def test_a_mail_folders_name_is_refused_as_a_part(self, part: str) -> None:
        with pytest.raises(AddressError, match=f"{part!r} can't be a part"):
            validate(f"fx-agents/{part}/x")


class TestFolders:
    def test_each_part_is_a_folder(self, tmp_path: Path) -> None:
        assert folder(tmp_path, "a/b/c") == tmp_path / "a" / "b" / "c"

    def test_the_folder_gives_back_the_address(self, tmp_path: Path) -> None:
        assert from_folder(tmp_path, tmp_path / "a" / "b") == "a/b"


class TestMatches:
    def test_a_star_matches_across_slashes(self) -> None:
        assert matches("fx-agents/arch/tech-lead", "fx-agents/*")

    def test_matching_is_case_sensitive(self) -> None:
        assert not matches("fx-agents/arch", "FX-*")
