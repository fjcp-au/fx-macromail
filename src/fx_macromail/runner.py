"""
The mover's lifecycle: hello, finding the microboxes, scans on an interval and on request, restarts, the inbound protocol on stdin, and bye.
"""

import logging
import os
import selectors
import signal
import time

from collections.abc import Callable, Iterator
from contextlib      import contextmanager, suppress
from dataclasses     import dataclass, field
from pathlib         import Path

from ._version  import __version__
from .config    import ConfigError
from .discovery import discover
from .protocol  import PROTOCOL, Bye, Error, Hello, ProtocolError, Restart, Seconds, parse_request
from .scanner   import Emitter, Mover
from .settings  import Settings, SettingsSource


LOG          = logging.getLogger(__name__)
READ_SIZE    = 65536
SIGNALS      = (signal.SIGTERM, signal.SIGINT)
EXIT_FAILURE = 1


@dataclass
class Runner:
    """
    Raises ConfigError if the settings (the macrospace config files) can't be used at startup. A restart is a startup, so there it reports the error and stops the mover.
    """

    emit:          Emitter
    interval:      Seconds
    root:          Path
    settings_file: SettingsSource
    settings:      Settings = field(init=False)
    mover:         Mover    = field(init=False)
    _buffer:       bytes    = field(default=b"",   init=False)
    _stopping:     bool     = field(default=False, init=False)
    _failed:       bool     = field(default=False, init=False)
    _next_scan:    Seconds  = field(default=0.0,   init=False)

    def __post_init__(self) -> None:
        self.settings = self.settings_file.load()
        self.mover    = Mover(self.emit)

    def run(self, input_fd: int) -> int:
        """
        Serves the protocol until stdin closes or SIGTERM or SIGINT arrives.
        """

        with _signal_wakeup(self.stop) as wakeup_fd, selectors.DefaultSelector() as selector:
            selector.register(input_fd,  selectors.EVENT_READ, self._read_input)
            selector.register(wakeup_fd, selectors.EVENT_READ, _drain)
            self._start()

            while not self._stopping:
                for key, _ in selector.select(max(0.0, self._next_scan - time.monotonic())):
                    key.data(key.fd)

                if not self._stopping and time.monotonic() >= self._next_scan:
                    self._scan()

        return self._finish()

    def run_once(self) -> int:
        """
        Finds the microboxes, then makes one delivery pass: the first scan sees each message, and the second, an interval later, moves the settled ones.
        """

        self._start()
        time.sleep(self.interval)
        self.mover.scan()
        return self._finish()

    def stop(self) -> None:
        self._stopping = True

    def _start(self) -> None:
        LOG.info("mover %s started under %s, scanning every %g s", __version__, self.root, self.interval)
        self.emit(Hello(__version__, PROTOCOL, self.interval))
        self._load()
        self._schedule()

    def _restart(self) -> None:
        try:
            self.settings = self.settings_file.load()

        except ConfigError as error:
            self.emit(Error(f"restart failed: {error}"))
            LOG.error("restart failed, stopping: %s", error)
            self._failed = True
            self.stop()
            return

        self._load()

    def _load(self) -> None:
        self.mover.load(paths := discover(self.root, self.settings))
        LOG.info("covering %d microboxes", len(paths))

    def _finish(self) -> int:
        self.mover.close()
        self.emit(Bye())
        LOG.info("mover stopped%s", " after a failed restart" if self._failed else "")
        return EXIT_FAILURE if self._failed else 0

    def _scan(self) -> None:
        self.mover.scan()
        self._schedule()

    def _schedule(self) -> None:
        self._next_scan = time.monotonic() + self.interval

    def _read_input(self, fd: int) -> None:
        if not (data := os.read(fd, READ_SIZE)):
            self._handle(self._buffer)
            self.stop()
            return

        *lines, self._buffer = (self._buffer + data).split(b"\n")

        for line in lines:
            self._handle(line)

    def _handle(self, line: bytes) -> None:
        # Once stopping, e.g. after a failed restart, the rest of what was read is not acted on.
        if self._stopping or not line.strip():
            return

        try:
            request = parse_request(line)

        except ProtocolError as error:
            self.emit(Error(str(error)))
            LOG.warning("a request was refused: %s", error)
            return

        if isinstance(request, Restart):
            self._restart()

        else:
            self.mover.scan()

        self._schedule()


@contextmanager
def _signal_wakeup(handler: Callable[[], None]) -> Iterator[int]:
    """
    Routes SIGTERM and SIGINT to the handler, and yields a file descriptor that becomes readable when one arrives, so a select wakes up.
    """

    read_fd, write_fd = os.pipe()
    os.set_blocking(read_fd,  False)
    os.set_blocking(write_fd, False)
    previous_fd       = signal.set_wakeup_fd(write_fd)
    previous          = {signum: signal.signal(signum, lambda *_: handler()) for signum in SIGNALS}

    try:
        yield read_fd

    finally:
        for signum, previous_handler in previous.items():
            signal.signal(signum, previous_handler)

        signal.set_wakeup_fd(previous_fd)
        os.close(read_fd)
        os.close(write_fd)


def _drain(fd: int) -> None:
    with suppress(BlockingIOError):
        os.read(fd, READ_SIZE)
