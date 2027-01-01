import io
import json
import logging
import os
import re
import stat
import sys

from datetime import datetime, timedelta
from pathlib  import Path
from typing   import Any

import pytest

from fx_macromail     import log
from fx_macromail.log import Formatter, Handler, Writer


FIXTURE   = Path(__file__).parent / "fixtures" / "log"
NOW       = datetime.fromisoformat("2026-12-05T00:12:03.481+08:00")
KEEP_DAYS = 30


def fixture(name: str) -> Any:
    return json.loads((FIXTURE / f"{name}.json").read_text(encoding="utf-8"))


def files(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.iterdir() if path.name.endswith(".log") and path.name != log.CURRENT)


class TestFixtureLines:
    @pytest.mark.parametrize("case", fixture("lines")["lines"], ids=lambda case: case["line"][:50])
    def test_a_line_is_the_fixtures(self, case: dict[str, object]) -> None:
        line = log.format_line(datetime.fromisoformat(str(case["time"])), str(case["level"]), int(str(case["pid"])), None if case["agent"] is None else str(case["agent"]), str(case["target"]), str(case["text"]))
        assert line == case["line"]

    @pytest.mark.parametrize("case", fixture("lines")["cut"])
    def test_a_long_line_is_cut_on_a_character_boundary(self, case: dict[str, object]) -> None:
        text = str(case["text_char"]) * int(str(case["text_count"]))
        line = log.format_line(datetime.fromisoformat(str(case["time"])), str(case["level"]), int(str(case["pid"])), None, str(case["target"]), text)

        assert len(line.encode()) == case["len"]
        assert line.endswith(str(case["ends_with"]))


class TestFixtureFiles:
    @pytest.mark.parametrize("case", fixture("files")["names"])
    def test_a_file_is_named_for_its_first_line(self, case: dict[str, str]) -> None:
        when = datetime.fromisoformat(case["time"])
        assert log.file_name(when) == case["name"]
        assert log.parse_file_name(case["name"]) == when

    def test_the_size_limit_is_the_fixtures(self) -> None:
        assert log.MAX_FILE_BYTES == fixture("files")["max_bytes"]

    @pytest.mark.parametrize("case", fixture("files")["rotation"])
    def test_a_new_file_is_due_at_midnight_in_the_files_own_offset_or_at_the_size(self, case: dict[str, object]) -> None:
        assert log.must_rotate(str(case["file"]), int(str(case["size"])), datetime.fromisoformat(str(case["now"]))) == case["rotate"]

    def test_files_older_than_thirty_days_go_and_other_names_stay(self) -> None:
        sweep = fixture("files")["sweep"]
        assert log.expired(sweep["files"], datetime.fromisoformat(sweep["now"]), keep_days=KEEP_DAYS) == sweep["deleted"]

    @pytest.mark.parametrize("case", fixture("files")["sweep_keep"], ids=lambda case: case["note"])
    def test_files_before_the_keep_since_time_go_and_later_ones_stay_as_the_fixture_says(self, case: dict[str, Any]) -> None:
        assert log.expired(case["files"], datetime.fromisoformat(case["now"]), case["keep_since"], keep_days=KEEP_DAYS) == case["deleted"]


class TestFixtureDrift:
    OWNER = Path("fx-microprotocol") / "crates" / "microprotocol-log" / "tests" / "fixture"

    def owner(self) -> Path:
        found = [parent / self.OWNER for parent in Path(__file__).resolve().parents if (parent / self.OWNER).is_dir()]

        if not found:
            pytest.skip(f"the fixture's owner, {self.OWNER}, is not checked out above {FIXTURE}: the copy can't be compared here")

        return found[0]

    @pytest.mark.parametrize("name", ["files.json", "lines.json"])
    def test_the_copy_is_the_owners(self, name: str) -> None:
        assert (FIXTURE / name).read_bytes() == (self.owner() / name).read_bytes()


class TestNames:
    def test_a_name_that_is_not_a_log_files_is_not_read(self) -> None:
        assert [log.parse_file_name(name) for name in ("current.log", "2026-13-99-000000+0800.log", "2026-12-05-000000+9999.log", "notes.txt")] == [None] * 4

    def test_a_file_that_cannot_be_read_is_always_due(self) -> None:
        assert log.must_rotate("current.log", 0, NOW)

    def test_the_levels_have_their_words(self) -> None:
        assert [log.level_name(level) for level in (1, 5, 10, 20, 25, 30, 40, 50, 60)] == ["trace", "trace", "debug", "info", "info", "warning", "error", "critical", "critical"]

    def test_a_level_is_found_by_its_word(self) -> None:
        assert [log.parse_level(word) for word in log.LEVELS] == [5, 10, 20, 30, 40, 50]

    def test_an_unknown_level_is_named(self) -> None:
        with pytest.raises(ValueError, match="unknown log level 'loud'"):
            log.parse_level("loud")

    def test_the_folder_follows_the_xdg_state_home(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, home: Path) -> None:
        assert log.logs_folder() == home / ".local" / "state" / "fx-macromail" / "logs"

        monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
        assert log.logs_folder() == tmp_path / "fx-macromail" / "logs"


class TestWriter:
    def test_nothing_is_made_until_the_first_line(self, tmp_path: Path) -> None:
        Writer(tmp_path / "logs" / "p", KEEP_DAYS)
        assert not (tmp_path / "logs").exists()

    def test_the_first_line_makes_a_private_folder_and_file_and_the_link(self, tmp_path: Path) -> None:
        folder = tmp_path / "logs" / "p"
        writer = Writer(folder, KEEP_DAYS)
        writer.write_line(NOW, "one")
        writer.close()

        [name] = files(folder)
        assert name == "2026-12-05-001203+0800.log"
        assert (folder / name).read_text(encoding="utf-8") == "one\n"
        assert os.readlink(folder / log.CURRENT) == name
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
        assert stat.S_IMODE((folder / name).stat().st_mode) == 0o600

    def test_writers_share_the_file_the_link_points_to(self, tmp_path: Path) -> None:
        first, second = Writer(tmp_path, KEEP_DAYS), Writer(tmp_path, KEEP_DAYS)

        for writer, text in ((first, "a"), (second, "b"), (first, "c")):
            writer.write_line(NOW, text)

        [name] = files(tmp_path)
        assert (tmp_path / name).read_text(encoding="utf-8") == "a\nb\nc\n"

    def test_a_new_file_starts_at_midnight_and_the_other_writer_follows(self, tmp_path: Path) -> None:
        first, second = Writer(tmp_path, KEEP_DAYS), Writer(tmp_path, KEEP_DAYS)
        first.write_line(NOW, "late")
        second.write_line(NOW, "later")
        first.write_line(NOW + timedelta(days=1), "next day")
        second.write_line(NOW + timedelta(days=1, seconds=1), "next day too")

        old, new = files(tmp_path)
        assert (tmp_path / old).read_text(encoding="utf-8") == "late\nlater\n"
        assert (tmp_path / new).read_text(encoding="utf-8") == "next day\nnext day too\n"
        assert os.readlink(tmp_path / log.CURRENT) == new

    def test_a_new_file_starts_at_the_size_limit(self, tmp_path: Path) -> None:
        writer = Writer(tmp_path, KEEP_DAYS)
        writer.write_line(NOW, "small")
        [name] = files(tmp_path)
        os.truncate(tmp_path / name, log.MAX_FILE_BYTES)

        writer.write_line(NOW + timedelta(seconds=1), "big")

        assert len(files(tmp_path)) == 2
        assert (tmp_path / files(tmp_path)[1]).read_text(encoding="utf-8") == "big\n"

    def test_the_writer_that_starts_a_file_deletes_the_old_ones_and_only_log_files(self, tmp_path: Path) -> None:
        old = tmp_path / "2026-01-01-000000+0800.log"
        old.write_text("old\n", encoding="utf-8")
        (tmp_path / "notes.txt").write_text("keep\n", encoding="utf-8")
        (tmp_path / "2026-01-02-000000+0800.log").mkdir()

        Writer(tmp_path, KEEP_DAYS).write_line(NOW, "now")

        assert files(tmp_path) == ["2026-01-02-000000+0800.log", "2026-12-05-001203+0800.log"]
        assert (tmp_path / "notes.txt").exists()

    @pytest.mark.parametrize("text", ["2026-01-02-000000+0800", "2026-01-02-000000+0800\n", "  2026-01-02-000000+0800  \n"])
    def test_files_before_the_keep_since_time_go_and_later_ones_stay(self, tmp_path: Path, text: str) -> None:
        folder = tmp_path / "logs" / "p"
        folder.mkdir(parents=True)
        (folder.parent / "KEEP-SINCE").write_text(text, encoding="utf-8")

        for name in ("2026-01-01-000000+0800.log", "2026-01-02-000000+0800.log", "2026-01-03-000000+0800.log"):
            (folder / name).write_text("x\n", encoding="utf-8")

        Writer(folder, KEEP_DAYS).write_line(NOW, "now")

        assert files(folder) == ["2026-01-02-000000+0800.log", "2026-01-03-000000+0800.log", "2026-12-05-001203+0800.log"]

    @pytest.mark.parametrize("text", ["", "junk", "2026-13-99-000000+0800"])
    def test_a_keep_since_that_does_not_parse_is_no_keep_since(self, tmp_path: Path, text: str) -> None:
        folder = tmp_path / "logs" / "p"
        folder.mkdir(parents=True)
        (folder.parent / "KEEP-SINCE").write_text(text, encoding="utf-8")
        (folder / "2026-01-03-000000+0800.log").write_text("x\n", encoding="utf-8")

        Writer(folder, KEEP_DAYS).write_line(NOW, "now")

        assert files(folder) == ["2026-12-05-001203+0800.log"]

    def test_a_keep_since_that_cannot_be_read_is_no_keep_since(self, tmp_path: Path) -> None:
        folder = tmp_path / "logs" / "p"
        folder.mkdir(parents=True)
        (folder.parent / "KEEP-SINCE").write_bytes(b"\xff\xfe")
        (folder / "2026-01-03-000000+0800.log").write_text("x\n", encoding="utf-8")

        Writer(folder, KEEP_DAYS).write_line(NOW, "now")

        assert files(folder) == ["2026-12-05-001203+0800.log"]

    def test_a_files_day_is_judged_in_its_own_offset(self) -> None:
        names = ["2026-01-02-000000+1100.log", "2026-01-02-000000+0800.log"]

        assert log.expired(names, NOW, "2026-01-02-230000+0800", keep_days=KEEP_DAYS) == ["2026-01-02-000000+1100.log"]
        assert log.expired(names, NOW, None, keep_days=KEEP_DAYS) == names

    def test_a_writer_that_waited_for_the_lock_follows_one_that_rotated(self, tmp_path: Path) -> None:
        first, second = Writer(tmp_path, KEEP_DAYS), Writer(tmp_path, KEEP_DAYS)
        first.write_line(NOW, "a")
        second._rotate(NOW)

        assert files(tmp_path) == ["2026-12-05-001203+0800.log"]
        second.write_line(NOW, "b")
        assert (tmp_path / files(tmp_path)[0]).read_text(encoding="utf-8") == "a\nb\n"

    def test_a_file_of_the_same_second_is_used_not_refused(self, tmp_path: Path) -> None:
        (tmp_path / "2026-12-05-001203+0800.log").write_text("made first\n", encoding="utf-8")

        Writer(tmp_path, KEEP_DAYS).write_line(NOW, "then")

        assert (tmp_path / "2026-12-05-001203+0800.log").read_text(encoding="utf-8") == "made first\nthen\n"
        assert os.readlink(tmp_path / log.CURRENT) == "2026-12-05-001203+0800.log"

    def test_a_missing_link_is_made_again(self, tmp_path: Path) -> None:
        writer = Writer(tmp_path, KEEP_DAYS)
        writer.write_line(NOW, "a")
        (tmp_path / log.CURRENT).unlink()

        writer.write_line(NOW, "b")

        assert os.readlink(tmp_path / log.CURRENT) == "2026-12-05-001203+0800.log"
        assert (tmp_path / "2026-12-05-001203+0800.log").read_text(encoding="utf-8") == "a\nb\n"

    def test_a_link_to_nothing_is_replaced(self, tmp_path: Path) -> None:
        (tmp_path / log.CURRENT).symlink_to("2020-01-01-000000+0800.log")

        Writer(tmp_path, KEEP_DAYS).write_line(NOW, "a")

        assert os.readlink(tmp_path / log.CURRENT) == "2026-12-05-001203+0800.log"

    def test_a_line_that_cannot_be_written_is_an_error_of_the_writer(self, tmp_path: Path) -> None:
        (tmp_path / "file").write_text("x", encoding="utf-8")

        with pytest.raises(OSError):
            Writer(tmp_path / "file" / "logs", KEEP_DAYS).write_line(NOW, "a")

    def test_a_character_that_cannot_be_encoded_is_replaced(self, tmp_path: Path) -> None:
        Writer(tmp_path, KEEP_DAYS).write_line(NOW, "a\ud800b")
        assert (tmp_path / files(tmp_path)[0]).read_bytes() == b"a?b\n"


class TestHandler:
    def record(self, text: str = "hello", level: int = logging.INFO, name: str = "fx_macromail.watch") -> logging.LogRecord:
        return logging.LogRecord(name, level, __file__, 1, text, None, None)

    def test_a_record_becomes_a_line(self) -> None:
        line = Formatter().format(self.record("two\nlines", logging.WARNING))
        assert re.fullmatch(rf"\d{{4}}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{{3}}[+-]\d\d:\d\d warning pid {os.getpid()} watch: two\\nlines", line)

    def test_an_agent_and_a_traceback_are_in_the_line(self) -> None:
        try:
            raise RuntimeError("boom")

        except RuntimeError:
            record          = self.record("failed")
            record.exc_info = sys.exc_info()

        line = Formatter("arch/mama").format(record)
        assert " agent arch/mama watch: failed\\nTraceback" in line
        assert "RuntimeError: boom" in line and "\n" not in line

    def test_a_record_with_no_process_has_pid_zero(self) -> None:
        record         = self.record()
        record.process = None
        assert " pid 0 " in Formatter().format(record)

    def test_a_write_that_fails_is_dropped(self, tmp_path: Path) -> None:
        (tmp_path / "file").write_text("x", encoding="utf-8")
        handler = Handler(Writer(tmp_path / "file" / "logs", KEEP_DAYS))
        handler.setFormatter(Formatter())

        handler.emit(self.record())
        handler.close()


class TestInit:
    def test_the_log_goes_to_the_file_and_to_stderr_alike(self, tmp_path: Path) -> None:
        stream = io.StringIO()
        log.init(logging.INFO, KEEP_DAYS, folder=tmp_path, stream=stream, echo=True)

        logging.getLogger("fx_macromail.mail").info("delivered x")
        logging.getLogger("fx_macromail.mail").debug("too fine")

        [name] = files(tmp_path)
        assert (tmp_path / name).read_text(encoding="utf-8") == stream.getvalue()
        assert re.search(r" info pid \d+ mail: delivered x\n$", stream.getvalue())
        assert "too fine" not in stream.getvalue()

    def test_without_the_echo_only_the_file_is_written(self, tmp_path: Path) -> None:
        stream = io.StringIO()
        log.init(logging.INFO, KEEP_DAYS, folder=tmp_path, stream=stream, echo=False)

        logging.getLogger("fx_macromail.mail").info("kept x")

        [name] = files(tmp_path)
        assert "kept x" in (tmp_path / name).read_text(encoding="utf-8")
        assert stream.getvalue() == ""

    def test_trace_is_below_debug(self, tmp_path: Path) -> None:
        stream = io.StringIO()
        log.init(log.TRACE, KEEP_DAYS, folder=tmp_path, stream=stream, echo=True)

        logging.getLogger("fx_macromail.wire").log(log.TRACE, "frame")

        assert " trace pid " in stream.getvalue()

    def test_a_second_start_replaces_the_handlers(self, tmp_path: Path) -> None:
        log.init(logging.INFO, KEEP_DAYS, folder=tmp_path, stream=io.StringIO(), echo=True)
        log.init(logging.INFO, KEEP_DAYS, folder=tmp_path, stream=io.StringIO(), echo=True)

        assert len([handler for handler in logging.getLogger("fx_macromail").handlers if not isinstance(handler, logging.NullHandler)]) == 2

    def test_the_default_stream_is_stderr(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        log.init(logging.INFO, KEEP_DAYS, folder=tmp_path, echo=True)

        logging.getLogger("fx_macromail.watch").info("up")

        assert " info pid " in capsys.readouterr().err

    def test_the_default_folder_is_under_the_user_state(self, home: Path) -> None:
        log.init(logging.INFO, KEEP_DAYS, stream=io.StringIO(), echo=True)

        logging.getLogger("fx_macromail.watch").info("up")

        assert (home / ".local" / "state" / "fx-macromail" / "logs" / log.CURRENT).is_symlink()


