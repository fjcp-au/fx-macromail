from pathlib import Path

from conftest import make_macrospace

from fx_macromail.macrospace import config_path, macrospace_root


def test_the_root_is_the_start_when_it_holds_a_macrospace(tmp_path: Path) -> None:
    make_macrospace(tmp_path)
    assert macrospace_root(tmp_path) == tmp_path


def test_the_root_is_the_nearest_directory_above_holding_a_macrospace(tmp_path: Path) -> None:
    inner = tmp_path / "space" / "group" / "inner"
    inner.mkdir(parents=True)
    make_macrospace(tmp_path)
    make_macrospace(tmp_path / "space")

    assert macrospace_root(inner) == tmp_path / "space"


def test_only_a_macrospace_directory_counts(tmp_path: Path) -> None:
    inner = tmp_path / "space" / "inner"
    inner.mkdir(parents=True)
    (tmp_path / "space" / "space.macrospace").write_text("{}\n", encoding="utf-8")
    (inner / ".macrospace").write_text("not a directory\n", encoding="utf-8")

    assert macrospace_root(inner) is None


def test_a_directory_that_cannot_be_looked_into_is_passed_over(tmp_path: Path) -> None:
    locked = tmp_path / "locked"
    inner  = locked / "inner"
    inner.mkdir(parents=True)
    make_macrospace(tmp_path)
    make_macrospace(locked)
    locked.chmod(0o200)

    try:
        assert macrospace_root(inner) == tmp_path

    finally:
        locked.chmod(0o755)


def test_the_config_path(tmp_path: Path) -> None:
    assert config_path(tmp_path) == tmp_path / ".macrospace" / "config.toml" == make_macrospace(tmp_path)
