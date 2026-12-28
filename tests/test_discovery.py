from pathlib import Path

from conftest import Spaces

from fx_macromail.discovery import Walk, discover
from fx_macromail.settings  import Settings


def test_a_root_with_a_microbox_is_the_only_one(spaces: Spaces) -> None:
    root = spaces.new("root", "root")
    spaces.new("root/inner", "inner")

    assert discover(root.root, Settings.shipped()) == [root.root]


def test_the_walk_stops_at_each_microbox_and_carries_on_into_its_siblings(spaces: Spaces) -> None:
    root = spaces.new("root")
    a    = spaces.new("root/a", "a")
    spaces.new("root/a/nested", "nested")
    spaces.new("root/b/plain")
    c    = spaces.new("root/b/deep/c", "c")
    d    = spaces.new("root/d", "d")

    assert discover(root.root, Settings.shipped()) == [a.root, c.root, d.root]


def test_excluded_names_and_symlinks_are_not_walked(spaces: Spaces) -> None:
    root = spaces.new("root")
    kept = spaces.new("root/kept", "kept")

    for name in (".hidden", "__pycache__", "__build", "node_modules", "target"):
        spaces.new(f"root/{name}/inside", "inside")

    (root.root / "link").symlink_to(kept.root)
    (root.root / "file.txt").write_text("not a directory", encoding="utf-8")

    assert discover(root.root, Settings.shipped()) == [kept.root]
    assert discover(root.root, Settings(exclude=())) == [
        root.root / ".hidden/inside", root.root / "__build/inside", root.root / "__pycache__/inside", kept.root, root.root / "node_modules/inside", root.root / "target/inside",
    ]


def test_the_exclusions_apply_below_the_root_only(spaces: Spaces) -> None:
    root = spaces.new(".dotted")
    box  = spaces.new(".dotted/box", "box")

    assert discover(root.root, Settings.shipped()) == [box.root]


def test_unreadable_and_missing_directories_are_skipped(spaces: Spaces, tmp_path: Path) -> None:
    root   = spaces.new("root")
    shut   = spaces.new("root/shut")
    spaces.new("root/shut/box", "box")
    open_  = spaces.new("root/open", "open")
    shut.root.chmod(0)

    try:
        assert discover(root.root, Settings.shipped()) == [open_.root]
        assert Walk.from_root(root.root, Settings.shipped()).unreadable == [shut.root]

    finally:
        shut.root.chmod(0o700)

    assert discover(tmp_path / "absent", Settings.shipped()) == []
    assert Walk.from_root(tmp_path / "absent", Settings.shipped()).unreadable == []

