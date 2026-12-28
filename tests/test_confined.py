import errno
import os
import time

from pathlib import Path

import pytest

from fx_macromail.confined import LinkedFolderError, create_new, folder, move, open_below, read_file, sweep_parts


@pytest.fixture
def space(tmp_path: Path) -> Path:
    (tmp_path / "space" / "mail" / "inbox").mkdir(parents=True)
    (tmp_path / "space" / "mail" / "archive").mkdir()
    (tmp_path / "elsewhere").mkdir()
    return tmp_path / "space"


@pytest.fixture
def elsewhere(tmp_path: Path) -> Path:
    return tmp_path / "elsewhere"


def names(fd: int) -> list[str]:
    with os.scandir(fd) as entries:
        return sorted(entry.name for entry in entries)


class TestFolder:
    def test_it_opens_the_folder_the_names_lead_to(self, space: Path) -> None:
        (space / "mail" / "inbox" / "a.md").write_text("a", encoding="utf-8")

        with folder(space, "mail", "inbox") as fd:
            assert names(fd) == ["a.md"]

        with pytest.raises(OSError):
            os.fstat(fd)

    def test_no_names_opens_the_space_itself(self, space: Path) -> None:
        with folder(space) as fd:
            assert names(fd) == ["mail"]

    @pytest.mark.parametrize("names_", [("mail",), ("mail", "inbox")])
    def test_a_link_below_the_space_is_refused_with_its_path(self, space: Path, elsewhere: Path, names_: tuple[str, ...]) -> None:
        link = space.joinpath(*names_)
        link.rename(link.with_name("aside"))
        link.symlink_to(elsewhere)

        with pytest.raises(LinkedFolderError) as caught:
            open_below(space, "mail", "inbox")

        assert caught.value.path == space.resolve().joinpath(*names_)
        assert caught.value.strerror == f"{caught.value.path} is a link"
        assert caught.value.errno == errno.ELOOP

    def test_a_link_to_a_folder_inside_the_space_is_refused_like_any_other(self, space: Path) -> None:
        (space / "docs").mkdir()
        _replace(space / "mail" / "inbox", space / "docs")

        with pytest.raises(LinkedFolderError):
            open_below(space, "mail", "inbox")

    def test_a_dangling_link_is_refused_as_a_link(self, space: Path, tmp_path: Path) -> None:
        _replace(space / "mail" / "inbox", tmp_path / "nowhere")

        with pytest.raises(LinkedFolderError):
            open_below(space, "mail", "inbox")

    def test_a_missing_folder_is_not_found(self, space: Path) -> None:
        with pytest.raises(FileNotFoundError):
            open_below(space, "mail", "outbox")

    def test_a_file_in_place_of_a_folder_is_not_a_link(self, space: Path) -> None:
        (space / "mail" / "outbox").write_text("x", encoding="utf-8")

        with pytest.raises(NotADirectoryError):
            open_below(space, "mail", "outbox")

    def test_a_name_that_vanishes_while_it_is_checked_is_not_taken_for_a_link(self, space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        (space / "mail" / "outbox").write_text("x", encoding="utf-8")

        def vanished(*args: object, **kwargs: object) -> os.stat_result:
            raise FileNotFoundError(errno.ENOENT, "gone")

        monkeypatch.setattr(os, "lstat", vanished)

        with pytest.raises(NotADirectoryError):
            open_below(space, "mail", "outbox")

    def test_the_space_may_be_reached_through_links(self, space: Path, tmp_path: Path) -> None:
        (tmp_path / "front").symlink_to(tmp_path / "space")
        (tmp_path / "front2").symlink_to(tmp_path / "front")

        with folder(tmp_path / "front2", "mail", "inbox") as fd:
            assert names(fd) == []

    def test_the_systems_own_links_are_followed_at_the_start(self, space: Path) -> None:  # pragma: no cover
        real = space.resolve()

        if not (Path("/var").is_symlink() and real.is_relative_to("/private/var")):
            pytest.skip("this system keeps its temporary folders under /private/var")

        through = Path("/var") / real.relative_to("/private/var")
        assert through != real

        with folder(through, "mail", "inbox") as fd:
            assert names(fd) == []

    def test_the_descriptor_is_closed_when_a_later_name_fails(self, space: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        opened: list[int] = []
        closed: list[int] = []
        real_open, real_close = os.open, os.close

        def spy_open(*args: object, **kwargs: object) -> int:
            fd = real_open(*args, **kwargs)  # type: ignore[arg-type]
            opened.append(fd)
            return fd

        def spy_close(fd: int) -> None:
            closed.append(fd)
            real_close(fd)

        monkeypatch.setattr(os, "open", spy_open)
        monkeypatch.setattr(os, "close", spy_close)

        with pytest.raises(FileNotFoundError):
            open_below(space, "mail", "outbox")

        assert sorted(opened) == sorted(closed)


class TestReadFile:
    def test_a_regular_file_is_read(self, space: Path) -> None:
        (space / "a.md").write_bytes(b"bytes")

        with folder(space) as fd:
            assert read_file(fd, "a.md") == b"bytes"

    def test_a_missing_file_is_not_found(self, space: Path) -> None:
        with folder(space) as fd, pytest.raises(FileNotFoundError):
            read_file(fd, "a.md")

    def test_a_link_is_refused_and_not_read(self, space: Path, elsewhere: Path) -> None:
        (elsewhere / "secret").write_text("secret", encoding="utf-8")
        (space / "a.md").symlink_to(elsewhere / "secret")

        with folder(space) as fd, pytest.raises(OSError) as caught:
            read_file(fd, "a.md")

        assert caught.value.errno == errno.ELOOP

    def test_a_second_hard_link_is_refused_only_when_asked(self, space: Path, elsewhere: Path) -> None:
        (elsewhere / "secret").write_text("secret", encoding="utf-8")
        os.link(elsewhere / "secret", space / "a.md")

        with folder(space) as fd:
            assert read_file(fd, "a.md") == b"secret"

            with pytest.raises(OSError) as caught:
                read_file(fd, "a.md", sole_link=True)

        assert caught.value.errno == errno.EMLINK

    def test_a_file_with_one_link_is_read_when_asked_for_a_sole_link(self, space: Path) -> None:
        (space / "a.md").write_bytes(b"bytes")

        with folder(space) as fd:
            assert read_file(fd, "a.md", sole_link=True) == b"bytes"

    @pytest.mark.parametrize("kind", ["directory", "fifo"])
    def test_what_is_not_a_regular_file_is_refused_without_waiting(self, space: Path, kind: str) -> None:
        match kind:
            case "directory":
                (space / "a.md").mkdir()

            case _:
                os.mkfifo(space / "a.md")

        with folder(space) as fd, pytest.raises(OSError) as caught:
            read_file(fd, "a.md")

        assert caught.value.errno in (errno.EINVAL, errno.EISDIR)


class TestCreateNew:
    def test_the_file_appears_whole_and_no_part_is_left(self, space: Path) -> None:
        with folder(space, "mail", "inbox") as fd:
            create_new(fd, "a.md", b"whole")
            assert names(fd) == ["a.md"]

        assert (space / "mail" / "inbox" / "a.md").read_bytes() == b"whole"

    def test_it_never_overwrites(self, space: Path) -> None:
        (space / "a.md").write_bytes(b"first")

        with folder(space) as fd, pytest.raises(FileExistsError):
            create_new(fd, "a.md", b"second")

        assert (space / "a.md").read_bytes() == b"first"
        assert sorted(path.name for path in space.iterdir()) == ["a.md", "mail"]

    def test_a_link_in_place_of_the_name_is_not_written_through(self, space: Path, elsewhere: Path) -> None:
        (space / "a.md").symlink_to(elsewhere / "target")

        with folder(space) as fd, pytest.raises(FileExistsError):
            create_new(fd, "a.md", b"second")

        assert list(elsewhere.iterdir()) == []

    def test_a_part_left_by_an_earlier_run_of_this_process_is_replaced(self, space: Path, elsewhere: Path) -> None:
        part = space / f".a.md.{os.getpid()}.part"
        part.symlink_to(elsewhere / "target")

        with folder(space) as fd:
            create_new(fd, "a.md", b"whole")

        assert (space / "a.md").read_bytes() == b"whole"
        assert list(elsewhere.iterdir()) == []
        assert not part.is_symlink()

    def test_a_part_that_cannot_be_cleared_is_an_error(self, space: Path) -> None:
        (space / f".a.md.{os.getpid()}.part").mkdir()

        with folder(space) as fd, pytest.raises(OSError):
            create_new(fd, "a.md", b"whole")

        assert not (space / "a.md").exists()

    def test_a_folder_swapped_for_a_link_after_the_open_is_still_the_one_written(self, space: Path, elsewhere: Path) -> None:
        inbox = space / "mail" / "inbox"

        with folder(space, "mail", "inbox") as fd:
            inbox.rename(space / "mail" / "inbox.real")
            inbox.symlink_to(elsewhere)
            create_new(fd, "a.md", b"whole")

        assert (space / "mail" / "inbox.real" / "a.md").read_bytes() == b"whole"
        assert list(elsewhere.iterdir()) == []


class TestMove:
    def test_it_renames_into_the_other_folder(self, space: Path) -> None:
        (space / "mail" / "inbox" / "a.md").write_text("a", encoding="utf-8")

        with folder(space, "mail", "inbox") as source, folder(space, "mail", "archive") as target:
            move(source, target, "a.md")

        assert (space / "mail" / "archive" / "a.md").read_text(encoding="utf-8") == "a"
        assert not (space / "mail" / "inbox" / "a.md").exists()

    def test_a_link_is_moved_as_a_link(self, space: Path, elsewhere: Path) -> None:
        (elsewhere / "target").write_text("target", encoding="utf-8")
        (space / "mail" / "inbox" / "a.md").symlink_to(elsewhere / "target")

        with folder(space, "mail", "inbox") as source, folder(space, "mail", "archive") as target:
            move(source, target, "a.md")

        assert (space / "mail" / "archive" / "a.md").is_symlink()
        assert (elsewhere / "target").read_text(encoding="utf-8") == "target"


class TestSweepParts:
    def test_old_parts_go_and_the_rest_stays(self, space: Path) -> None:
        inbox = space / "mail" / "inbox"
        old   = time.time() - 600

        for name in (".a.md.1.part", ".b.md.2.part"):
            (inbox / name).write_text("x", encoding="utf-8")

        (inbox / ".b.md.2.part").write_text("fresh", encoding="utf-8")
        (inbox / "c.md").write_text("c", encoding="utf-8")
        (inbox / ".d.md").write_text("d", encoding="utf-8")
        os.utime(inbox / ".a.md.1.part", (old, old))
        os.utime(inbox / "c.md", (old, old))

        with folder(space, "mail", "inbox") as fd:
            sweep_parts(fd, ".*.part", time.time() - 60)

        assert sorted(path.name for path in inbox.iterdir()) == [".b.md.2.part", ".d.md", "c.md"]

    def test_a_link_named_like_a_part_is_removed_and_not_followed(self, space: Path, elsewhere: Path) -> None:
        (elsewhere / "target").write_text("target", encoding="utf-8")
        (space / ".a.md.1.part").symlink_to(elsewhere / "target")

        with folder(space) as fd:
            sweep_parts(fd, ".*.part", time.time() + 60)

        assert not (space / ".a.md.1.part").is_symlink()
        assert (elsewhere / "target").read_text(encoding="utf-8") == "target"

    def test_one_that_cannot_be_removed_is_passed_over(self, space: Path) -> None:
        (space / ".a.md.1.part").mkdir()
        (space / ".b.md.2.part").write_text("x", encoding="utf-8")

        with folder(space) as fd:
            sweep_parts(fd, ".*.part", time.time() + 60)

        assert sorted(path.name for path in space.iterdir()) == [".a.md.1.part", "mail"]


def _replace(path: Path, target: Path) -> None:
    if path.is_dir() and not path.is_symlink():  # pragma: no branch
        path.rmdir()

    path.symlink_to(target)
