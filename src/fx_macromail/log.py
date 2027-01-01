"""
The suite's plain log: the line, the levels, the files and the writer shared by every program, as a `logging` handler and formatter.
"""

import fcntl
import logging
import os
import re
import sys

from contextlib import suppress
from datetime   import datetime, time, timedelta, timezone
from pathlib    import Path
from typing     import TextIO


PROGRAM         = "fx-macromail"
PACKAGE         = "fx_macromail"
TRACE           = 5
LEVELS          = {"trace": TRACE, "debug": logging.DEBUG, "info": logging.INFO, "warning": logging.WARNING, "error": logging.ERROR, "critical": logging.CRITICAL}
MAX_LINE_BYTES  = 64 * 1024
KEPT_BYTES      = 65496
MAX_FILE_BYTES  = 10 * 1024 * 1024
CURRENT         = "current.log"
KEEP_SINCE      = "KEEP-SINCE"
LOCK            = ".rotate.lock"
CURRENT_PART    = ".current.log.part"
FILE_NAME       = re.compile(r"(\d{4})-(\d{2})-(\d{2})-(\d{2})(\d{2})(\d{2})([+-])(\d{2})(\d{2})\.log")

type Identity = tuple[int, int]
type Days     = int


def parse_level(name: str) -> int:
    """
    Raises ValueError, naming the value, for a level that isn't one of the six.
    """

    if (level := LEVELS.get(name)) is None:
        raise ValueError(f"unknown log level {name!r}: use one of {', '.join(LEVELS)}")

    return level


def level_name(level: int) -> str:
    """
    The lowercase word for a Python level number, the nearest one at or below it; below trace is trace.
    """

    return next((name for name, number in reversed(LEVELS.items()) if level >= number), "trace")


def format_line(when: datetime, level: str, pid: int, agent: str | None, target: str, text: str) -> str:
    """
    One line, with no break in it, cut to the line limit.
    """

    where = f" agent {agent}" if agent else ""
    text  = text.replace("\r", "\\r").replace("\n", "\\n")
    return _fit(f"{when.isoformat(timespec='milliseconds')} {level} pid {pid}{where} {target}: {text}")


def file_name(when: datetime) -> str:
    return when.strftime("%Y-%m-%d-%H%M%S%z") + ".log"


def parse_file_name(name: str) -> datetime | None:
    """
    The time of the file's first line, in the offset the name gives; None for a name that is not a log file's.
    """

    if (match := FILE_NAME.fullmatch(name)) is None:
        return None

    year, month, day, hour, minute, second, sign, off_hours, off_minutes = match.groups()
    offset = timedelta(hours=int(off_hours), minutes=int(off_minutes)) * (-1 if sign == "-" else 1)

    try:
        return datetime(int(year), int(month), int(day), int(hour), int(minute), int(second), tzinfo=timezone(offset))

    except ValueError:
        return None


def must_rotate(name: str, size: int, now: datetime) -> bool:
    """
    Midnight is the next one in the file's own offset, so writers in different offsets judge alike; a name that can't be read is always due.
    """

    if (start := parse_file_name(name)) is None:
        return True

    return size >= MAX_FILE_BYTES or now >= _next_midnight(start)


def expired(names: list[str], now: datetime, keep_since: str | None = None, *, keep_days: Days) -> list[str]:
    """
    The log files that began more than `keep_days` ago and whose day ended at or before `keep_since`, the text of the KEEP-SINCE file; other names are never listed.
    """

    keep   = _keep_time(keep_since)
    oldest = now - timedelta(days=keep_days)
    return [name for name in names if (start := parse_file_name(name)) is not None and start < oldest and (keep is None or _next_midnight(start) <= keep)]


def _keep_time(text: str | None) -> datetime | None:
    return None if text is None else parse_file_name(text.strip() + ".log")


def _next_midnight(start: datetime) -> datetime:
    return datetime.combine(start.date() + timedelta(days=1), time(), tzinfo=start.tzinfo)


def logs_folder() -> Path:
    state = os.environ.get("XDG_STATE_HOME")
    base  = Path(state) if state else Path.home() / ".local" / "state"
    return base / PROGRAM / "logs"


def init(level: int, keep_days: Days, *, echo: bool, folder: Path | None = None, agent: str | None = None, stream: TextIO | None = None) -> None:
    """
    Sends the package's log to its file and, when `echo` is true, to stderr, each line the same; any handlers a former call set are replaced.
    `echo` has no default, so each caller chooses.
    """

    logger = logging.getLogger(PACKAGE)
    logger.setLevel(level)
    logger.propagate = False

    for handler in [handler for handler in logger.handlers if isinstance(handler, (Handler, _Stderr))]:
        logger.removeHandler(handler)
        handler.close()

    formatter = Formatter(agent)
    file      = Handler(Writer(folder or logs_folder(), keep_days))
    handlers: list[logging.Handler] = [file, _Stderr(stream or sys.stderr)] if echo else [file]

    for new in handlers:
        new.setFormatter(formatter)
        logger.addHandler(new)


class Formatter(logging.Formatter):
    def __init__(self, agent: str | None = None) -> None:
        super().__init__()
        self.agent = agent

    def format(self, record: logging.LogRecord) -> str:
        text = record.getMessage()

        if record.exc_info:
            text += "\n" + self.formatException(record.exc_info)

        return format_line(record_time(record), level_name(record.levelno), record.process or 0, self.agent, _target(record.name), text)


class Handler(logging.Handler):
    """
    Writes each record to the log files; a record that can't be written is dropped, never an error of the program's.
    """

    def __init__(self, writer: Writer) -> None:
        super().__init__()
        self.writer = writer

    def emit(self, record: logging.LogRecord) -> None:
        with suppress(OSError):
            self.writer.write_line(record_time(record), self.format(record))

    def close(self) -> None:
        self.writer.close()
        super().close()


class _Stderr(logging.StreamHandler[TextIO]):
    pass


class Writer:
    """
    One writer of a folder's files, shared with every other writer of it: see docs/logging.md in fx-microprotocol.
    Nothing is made until the first line.
    """

    def __init__(self, folder: Path, keep_days: Days) -> None:
        self.folder                  = folder
        self.keep_days               = keep_days
        self._fd:   int      | None = None
        self._name: str      | None = None
        self._id:   Identity | None = None

    def write_line(self, now: datetime, line: str) -> None:
        """
        Raises OSError when the line can't be written.
        """

        self._follow(now)
        assert self._fd is not None
        os.write(self._fd, (line + "\n").encode("utf-8", "replace"))

    def close(self) -> None:
        self._drop()

    def _follow(self, now: datetime) -> None:
        if self._fd is None or not self._is_current():
            self._reopen()

        if self._fd is None or must_rotate(self._name or "", os.fstat(self._fd).st_size, now):
            self._rotate(now)

    def _is_current(self) -> bool:
        try:
            stat = (self.folder / CURRENT).stat()

        except FileNotFoundError:
            return False

        return (stat.st_dev, stat.st_ino) == self._id

    def _reopen(self) -> None:
        """
        Opens the file `current.log` points to, if there is one.
        """

        self._drop()

        try:
            name = Path(os.readlink(self.folder / CURRENT)).name
            self._adopt(os.open(self.folder / name, os.O_WRONLY | os.O_APPEND), name)

        except OSError:
            pass

    def _adopt(self, fd: int, name: str) -> None:
        self._drop()
        stat       = os.fstat(fd)
        self._fd   = fd
        self._name = name
        self._id   = (stat.st_dev, stat.st_ino)

    def _drop(self) -> None:
        if self._fd is not None:
            os.close(self._fd)

        self._fd = self._name = self._id = None

    def _rotate(self, now: datetime) -> None:
        os.makedirs(self.folder, mode=0o700, exist_ok=True)

        with _locked(self.folder / LOCK):
            self._reopen()

            # Another writer may have rotated while this one waited for the lock.
            if self._fd is not None and not must_rotate(self._name or "", os.fstat(self._fd).st_size, now):
                return

            name = file_name(now)
            self._adopt(_create(self.folder / name), name)
            self._point_to(name)
            self._sweep(now)

    def _point_to(self, name: str) -> None:
        part = self.folder / CURRENT_PART
        part.unlink(missing_ok=True)
        part.symlink_to(name)
        part.replace(self.folder / CURRENT)

    def _keep_since(self) -> str | None:
        try:
            return (self.folder.parent / KEEP_SINCE).read_text(encoding="utf-8")

        except (OSError, UnicodeDecodeError):
            return None

    def _sweep(self, now: datetime) -> None:
        for name in expired([path.name for path in self.folder.iterdir()], now, self._keep_since(), keep_days=self.keep_days):
            with suppress(OSError):
                (self.folder / name).unlink()


def record_time(record: logging.LogRecord) -> datetime:
    return datetime.fromtimestamp(record.created).astimezone()


def _target(name: str) -> str:
    return name.removeprefix(f"{PACKAGE}.")


def _fit(line: str) -> str:
    data = line.encode("utf-8", "replace")

    if len(data) <= MAX_LINE_BYTES:
        return line

    kept = data[:KEPT_BYTES].decode("utf-8", "ignore")
    return f"{kept}… (cut, {len(data) - len(kept.encode())} bytes)"


def _create(path: Path) -> int:
    """
    A new file, or the one of that name if another writer made it in the same second.
    """

    try:
        return os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_EXCL, 0o600)

    except FileExistsError:
        return os.open(path, os.O_WRONLY | os.O_APPEND)


class _locked:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.fd   = -1

    def __enter__(self) -> None:
        self.fd = os.open(self.path, os.O_WRONLY | os.O_CREAT, 0o600)
        fcntl.flock(self.fd, fcntl.LOCK_EX)

    def __exit__(self, *_: object) -> None:
        os.close(self.fd)
