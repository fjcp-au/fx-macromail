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

from conftest import Recorder, Spaces, envelope_text, make_macrospace

from fx_macromail          import log
from fx_macromail.__main__ import main
from fx_macromail.log      import Formatter, Handler, Writer
from fx_macromail.protocol import Restart
from fx_macromail.runner   import Runner
from fx_macromail.scanner  import Mover
from fx_macromail.settings import SettingsSource


ID      = "20261031094458-mica-macs.md"
FIXTURE = Path(__file__).parent / "fixtures" / "log"
NOW     = datetime.fromisoformat("2026-12-05T00:12:03.481+08:00")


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
        assert log.expired(sweep["files"], datetime.fromisoformat(sweep["now"])) == sweep["deleted"]

    @pytest.mark.parametrize("case", fixture("files")["sweep_keep"], ids=lambda case: case["note"])
    def test_files_before_the_keep_since_time_go_and_later_ones_stay_as_the_fixture_says(self, case: dict[str, Any]) -> None:
        assert log.expired(case["files"], datetime.fromisoformat(case["now"]), case["keep_since"]) == case["deleted"]


class TestFixtureDrift:
    OWNER = Path("fx-microprotocol") / "crates" / "microprotocol-log" / "tests" / "fixture"

    def owner(self) -> Path:
        found = [parent / self.OWNER for parent in Path(__file__).resolve().parents if (parent / self.OWNER).is_dir()]
        assert found, f"the fixture's owner, {self.OWNER}, is not found above {FIXTURE}"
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
        assert log.logs_folder() == home / ".local" / "state" / "fx-agents" / "logs" / "fx-macromail"

        monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
        assert log.logs_folder() == tmp_path / "fx-agents" / "logs" / "fx-macromail"


class TestWriter:
    def test_nothing_is_made_until_the_first_line(self, tmp_path: Path) -> None:
        Writer(tmp_path / "logs" / "p")
        assert not (tmp_path / "logs").exists()

    def test_the_first_line_makes_a_private_folder_and_file_and_the_link(self, tmp_path: Path) -> None:
        folder = tmp_path / "logs" / "p"
        writer = Writer(folder)
        writer.write_line(NOW, "one")
        writer.close()

        [name] = files(folder)
        assert name == "2026-12-05-001203+0800.log"
        assert (folder / name).read_text(encoding="utf-8") == "one\n"
        assert os.readlink(folder / log.CURRENT) == name
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
        assert stat.S_IMODE((folder / name).stat().st_mode) == 0o600

    def test_writers_share_the_file_the_link_points_to(self, tmp_path: Path) -> None:
        first, second = Writer(tmp_path), Writer(tmp_path)

        for writer, text in ((first, "a"), (second, "b"), (first, "c")):
            writer.write_line(NOW, text)

        [name] = files(tmp_path)
        assert (tmp_path / name).read_text(encoding="utf-8") == "a\nb\nc\n"

    def test_a_new_file_starts_at_midnight_and_the_other_writer_follows(self, tmp_path: Path) -> None:
        first, second = Writer(tmp_path), Writer(tmp_path)
        first.write_line(NOW, "late")
        second.write_line(NOW, "later")
        first.write_line(NOW + timedelta(days=1), "next day")
        second.write_line(NOW + timedelta(days=1, seconds=1), "next day too")

        old, new = files(tmp_path)
        assert (tmp_path / old).read_text(encoding="utf-8") == "late\nlater\n"
        assert (tmp_path / new).read_text(encoding="utf-8") == "next day\nnext day too\n"
        assert os.readlink(tmp_path / log.CURRENT) == new

    def test_a_new_file_starts_at_the_size_limit(self, tmp_path: Path) -> None:
        writer = Writer(tmp_path)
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

        Writer(tmp_path).write_line(NOW, "now")

        assert files(tmp_path) == ["2026-01-02-000000+0800.log", "2026-12-05-001203+0800.log"]
        assert (tmp_path / "notes.txt").exists()

    @pytest.mark.parametrize("text", ["2026-01-02-000000+0800", "2026-01-02-000000+0800\n", "  2026-01-02-000000+0800  \n"])
    def test_files_before_the_keep_since_time_go_and_later_ones_stay(self, tmp_path: Path, text: str) -> None:
        folder = tmp_path / "logs" / "p"
        folder.mkdir(parents=True)
        (folder.parent / "KEEP-SINCE").write_text(text, encoding="utf-8")

        for name in ("2026-01-01-000000+0800.log", "2026-01-02-000000+0800.log", "2026-01-03-000000+0800.log"):
            (folder / name).write_text("x\n", encoding="utf-8")

        Writer(folder).write_line(NOW, "now")

        assert files(folder) == ["2026-01-02-000000+0800.log", "2026-01-03-000000+0800.log", "2026-12-05-001203+0800.log"]

    @pytest.mark.parametrize("text", ["", "junk", "2026-13-99-000000+0800"])
    def test_a_keep_since_that_does_not_parse_is_no_keep_since(self, tmp_path: Path, text: str) -> None:
        folder = tmp_path / "logs" / "p"
        folder.mkdir(parents=True)
        (folder.parent / "KEEP-SINCE").write_text(text, encoding="utf-8")
        (folder / "2026-01-03-000000+0800.log").write_text("x\n", encoding="utf-8")

        Writer(folder).write_line(NOW, "now")

        assert files(folder) == ["2026-12-05-001203+0800.log"]

    def test_a_keep_since_that_cannot_be_read_is_no_keep_since(self, tmp_path: Path) -> None:
        folder = tmp_path / "logs" / "p"
        folder.mkdir(parents=True)
        (folder.parent / "KEEP-SINCE").write_bytes(b"\xff\xfe")
        (folder / "2026-01-03-000000+0800.log").write_text("x\n", encoding="utf-8")

        Writer(folder).write_line(NOW, "now")

        assert files(folder) == ["2026-12-05-001203+0800.log"]

    def test_a_files_day_is_judged_in_its_own_offset(self) -> None:
        names = ["2026-01-02-000000+1100.log", "2026-01-02-000000+0800.log"]

        assert log.expired(names, NOW, "2026-01-02-230000+0800") == ["2026-01-02-000000+1100.log"]
        assert log.expired(names, NOW, None) == names

    def test_a_writer_that_waited_for_the_lock_follows_one_that_rotated(self, tmp_path: Path) -> None:
        first, second = Writer(tmp_path), Writer(tmp_path)
        first.write_line(NOW, "a")
        second._rotate(NOW)

        assert files(tmp_path) == ["2026-12-05-001203+0800.log"]
        second.write_line(NOW, "b")
        assert (tmp_path / files(tmp_path)[0]).read_text(encoding="utf-8") == "a\nb\n"

    def test_a_file_of_the_same_second_is_used_not_refused(self, tmp_path: Path) -> None:
        (tmp_path / "2026-12-05-001203+0800.log").write_text("made first\n", encoding="utf-8")

        Writer(tmp_path).write_line(NOW, "then")

        assert (tmp_path / "2026-12-05-001203+0800.log").read_text(encoding="utf-8") == "made first\nthen\n"
        assert os.readlink(tmp_path / log.CURRENT) == "2026-12-05-001203+0800.log"

    def test_a_missing_link_is_made_again(self, tmp_path: Path) -> None:
        writer = Writer(tmp_path)
        writer.write_line(NOW, "a")
        (tmp_path / log.CURRENT).unlink()

        writer.write_line(NOW, "b")

        assert os.readlink(tmp_path / log.CURRENT) == "2026-12-05-001203+0800.log"
        assert (tmp_path / "2026-12-05-001203+0800.log").read_text(encoding="utf-8") == "a\nb\n"

    def test_a_link_to_nothing_is_replaced(self, tmp_path: Path) -> None:
        (tmp_path / log.CURRENT).symlink_to("2020-01-01-000000+0800.log")

        Writer(tmp_path).write_line(NOW, "a")

        assert os.readlink(tmp_path / log.CURRENT) == "2026-12-05-001203+0800.log"

    def test_a_line_that_cannot_be_written_is_an_error_of_the_writer(self, tmp_path: Path) -> None:
        (tmp_path / "file").write_text("x", encoding="utf-8")

        with pytest.raises(OSError):
            Writer(tmp_path / "file" / "logs").write_line(NOW, "a")

    def test_a_character_that_cannot_be_encoded_is_replaced(self, tmp_path: Path) -> None:
        Writer(tmp_path).write_line(NOW, "a\ud800b")
        assert (tmp_path / files(tmp_path)[0]).read_bytes() == b"a?b\n"


class TestHandler:
    def record(self, text: str = "hello", level: int = logging.INFO, name: str = "fx_macromail.scanner") -> logging.LogRecord:
        return logging.LogRecord(name, level, __file__, 1, text, None, None)

    def test_a_record_becomes_a_line(self) -> None:
        line = Formatter().format(self.record("two\nlines", logging.WARNING))
        assert re.fullmatch(rf"\d{{4}}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{{3}}[+-]\d\d:\d\d warning pid {os.getpid()} scanner: two\\nlines", line)

    def test_an_agent_and_a_traceback_are_in_the_line(self) -> None:
        try:
            raise RuntimeError("boom")

        except RuntimeError:
            record          = self.record("failed")
            record.exc_info = sys.exc_info()

        line = Formatter("arch/mama").format(record)
        assert " agent arch/mama scanner: failed\\nTraceback" in line
        assert "RuntimeError: boom" in line and "\n" not in line

    def test_a_record_with_no_process_has_pid_zero(self) -> None:
        record         = self.record()
        record.process = None
        assert " pid 0 " in Formatter().format(record)

    def test_a_write_that_fails_is_dropped(self, tmp_path: Path) -> None:
        (tmp_path / "file").write_text("x", encoding="utf-8")
        handler = Handler(Writer(tmp_path / "file" / "logs"))
        handler.setFormatter(Formatter())

        handler.emit(self.record())
        handler.close()


class TestInit:
    def test_the_log_goes_to_the_file_and_to_stderr_alike(self, tmp_path: Path) -> None:
        stream = io.StringIO()
        log.init(logging.INFO, folder=tmp_path, stream=stream)

        logging.getLogger("fx_macromail.scanner").info("delivered x")
        logging.getLogger("fx_macromail.scanner").debug("too fine")

        [name] = files(tmp_path)
        assert (tmp_path / name).read_text(encoding="utf-8") == stream.getvalue()
        assert re.search(r" info pid \d+ scanner: delivered x\n$", stream.getvalue())
        assert "too fine" not in stream.getvalue()

    def test_without_the_echo_only_the_file_is_written(self, tmp_path: Path) -> None:
        stream = io.StringIO()
        log.init(logging.INFO, folder=tmp_path, stream=stream, echo=False)

        logging.getLogger("fx_macromail.mail").info("kept x")

        [name] = files(tmp_path)
        assert "kept x" in (tmp_path / name).read_text(encoding="utf-8")
        assert stream.getvalue() == ""

    def test_trace_is_below_debug(self, tmp_path: Path) -> None:
        stream = io.StringIO()
        log.init(log.TRACE, folder=tmp_path, stream=stream)

        logging.getLogger("fx_macromail.wire").log(log.TRACE, "frame")

        assert " trace pid " in stream.getvalue()

    def test_a_second_start_replaces_the_handlers(self, tmp_path: Path) -> None:
        log.init(logging.INFO, folder=tmp_path, stream=io.StringIO())
        log.init(logging.INFO, folder=tmp_path, stream=io.StringIO())

        assert len([handler for handler in logging.getLogger("fx_macromail").handlers if not isinstance(handler, logging.NullHandler)]) == 2

    def test_the_default_stream_is_stderr(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        log.init(logging.INFO, folder=tmp_path)

        logging.getLogger("fx_macromail.runner").info("up")

        assert " info pid " in capsys.readouterr().err

    def test_the_default_folder_is_under_the_user_state(self, home: Path) -> None:
        log.init(logging.INFO, stream=io.StringIO())

        logging.getLogger("fx_macromail.runner").info("up")

        assert (home / ".local" / "state" / "fx-agents" / "logs" / "fx-macromail" / log.CURRENT).is_symlink()


class TestMoverLines:
    @pytest.fixture(autouse=True)
    def debug(self, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.DEBUG, logger="fx_macromail")

    def lines(self, caplog: pytest.LogCaptureFixture) -> list[tuple[str, str, str]]:
        return [(record.levelname, record.name.removeprefix("fx_macromail."), record.getMessage()) for record in caplog.records]

    def test_a_delivery_is_logged_at_debug(self, caplog: pytest.LogCaptureFixture, mover: Mover, spaces: Spaces) -> None:
        mica, macs = spaces.new("mica", "mica"), spaces.new("macs", "macs")
        mica.post(ID, envelope_text("mica", "macs"))
        mover.load([mica.root, macs.root])
        caplog.clear()

        mover.scan()

        assert self.lines(caplog) == [("DEBUG", "scanner", f"delivered {ID} from mica to macs: {macs.microbox.inbox / ID}")]

    def test_a_hold_is_logged_once_at_warning_and_its_withdrawal_at_debug(self, caplog: pytest.LogCaptureFixture, mover: Mover, spaces: Spaces) -> None:
        mica   = spaces.new("mica", "mica")
        sent   = mica.post(ID, envelope_text("mica", "isos"))
        mover.load([mica.root])
        caplog.clear()

        mover.scan()
        mover.scan()
        sent.unlink()
        mover.scan()

        assert self.lines(caplog) == [
            ("WARNING", "scanner", f"held {ID} (unknown-address) in {mica.microbox.outbox}: no microbox has the address 'isos'"),
            ("DEBUG",   "scanner", f"withdrawn: {sent} is gone or its microbox is not usable"),
        ]

    def test_a_microbox_that_is_not_usable_is_logged_when_the_report_changes(self, caplog: pytest.LogCaptureFixture, mover: Mover, spaces: Spaces) -> None:
        bare = spaces.new("bare")
        mover.load([bare.root])
        mover.scan()

        [warning] = [line for line in self.lines(caplog) if line[0] == "WARNING"]
        assert warning[1] == "scanner" and warning[2].startswith(f"microbox {bare.root} is bad-config: ")

    def test_a_pass_logs_its_start_the_boxes_covered_and_its_stop(self, caplog: pytest.LogCaptureFixture, recorder: Recorder, spaces: Spaces, home: Path) -> None:
        spaces.new("mica", "mica")
        runner = Runner(recorder, 0.01, spaces.directory, SettingsSource((home / "none.toml",)))

        runner.run_once()

        assert [(level, target) for level, target, _ in self.lines(caplog) if target == "runner"] == [("INFO", "runner")] * 3
        assert [text for _, target, text in self.lines(caplog) if target == "runner"][1:] == ["covering 1 microboxes", "mover stopped"]

    def test_a_bad_request_and_a_failed_restart_are_logged(self, caplog: pytest.LogCaptureFixture, recorder: Recorder, spaces: Spaces, home: Path) -> None:
        settings = home / "macrospace.toml"
        runner   = Runner(recorder, 60, spaces.directory, SettingsSource((settings,)))
        caplog.clear()

        runner._handle(b"nope")
        settings.write_text('format = "fx-macrospace-config"\nversion = 2\nexclude = 7\n', encoding="utf-8")
        runner._handle(Restart().to_line().encode())
        runner._finish()

        assert [(level, text.split(":")[0]) for level, _, text in self.lines(caplog)] == [
            ("WARNING", "a request was refused"),
            ("ERROR",   "restart failed, stopping"),
            ("INFO",    "mover stopped after a failed restart"),
        ]


class TestRunLog:
    def test_the_mover_logs_to_stderr_and_to_its_file(self, spaces: Spaces, home: Path, capsys: pytest.CaptureFixture[str]) -> None:
        spaces.new("mica", "mica")

        assert main(["run", "--root", str(spaces.directory), "-n", "0.01", "--once", "--log-level", "debug"]) == 0

        err    = capsys.readouterr().err
        folder = home / ".local" / "state" / "fx-agents" / "logs" / "fx-macromail"
        [name] = files(folder)
        assert (folder / name).read_text(encoding="utf-8") == err
        assert " info pid " in err and "runner: covering 1 microboxes\n" in err

    def test_the_default_level_is_info(self, spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
        mica = spaces.new("mica", "mica")
        mica.post(ID, envelope_text("mica", "isos"))
        spaces.new("macs", "macs").post(ID, envelope_text("macs", "mica"))

        main(["run", "--root", str(spaces.directory), "-n", "0.01", "--once"])

        err = capsys.readouterr().err
        assert " info pid " in err and " warning pid " in err and " debug pid " not in err

    def test_an_unknown_level_is_refused_by_name(self, spaces: Spaces, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as caught:
            main(["run", "--root", str(spaces.directory), "--log-level", "loud"])

        assert caught.value.code == 2
        assert "invalid choice: 'loud'" in capsys.readouterr().err

    def test_settings_that_cannot_be_used_are_logged_as_an_error(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        settings = make_macrospace(tmp_path)
        settings.chmod(0)

        try:
            assert main(["run", "-r", str(tmp_path), "--once"]) == 1

        finally:
            settings.chmod(0o600)

        assert " error pid " in capsys.readouterr().err
