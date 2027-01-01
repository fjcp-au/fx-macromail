"""
Watching: which messages a pass finds and in what order, running the command, the loop and the lock.
"""

import logging
import os
import shlex
import sys
import threading
import time

from collections.abc import Callable, Iterator
from dataclasses     import replace
from pathlib         import Path

import pytest

from fx_macromail.envelope   import Priority
from fx_macromail.mail       import Mail
from fx_macromail.mailbox    import alias
from fx_macromail.postoffice import PostOffice
from fx_macromail.watch      import Arrival, Watcher, WatchError, watch_lock

from test_mail import HELLO, mail_of


@pytest.fixture
def me(office: PostOffice, tmp_path: Path) -> Mail:
    return mail_of(office, tmp_path, "fx/me")


@pytest.fixture
def you(office: PostOffice, tmp_path: Path) -> Mail:
    return mail_of(office, tmp_path, "fx/you")


@pytest.fixture
def record(tmp_path: Path) -> Path:
    return tmp_path / "record.txt"


def recorder(record: Path, then: str = "") -> str:
    """
    A command that appends its arguments to `record`, a line a run, then runs `then`.
    """

    script = f"import sys; open({str(record)!r}, 'a').write(' '.join(sys.argv[1:]) + chr(10)); {then}"
    return shlex.join([sys.executable, "-c", script])


def watcher(office: PostOffice, command: str, watch_interval: float = 1, watch_timeout: float = 30) -> Watcher:
    return Watcher.from_command(office, command, replace(office.settings(), watch_interval=watch_interval, watch_timeout=watch_timeout))


class TestArrivals:
    def test_the_first_pass_finds_what_waits_then_only_what_is_new(self, office: PostOffice, me: Mail, you: Mail) -> None:
        first   = me.send("fx/you", HELLO)
        watch   = watcher(office, "true")

        assert [arrival.id for arrival in watch.arrivals()] == [first.id]
        assert watch.arrivals() == []

        second = you.send("fx/me", HELLO)
        assert watch.arrivals() == [Arrival("fx/me", second.id, Priority.NORMAL, me.mailbox.inbox / f"{second.id}.md")]

    def test_kept_mail_never_runs(self, office: PostOffice, me: Mail, you: Mail) -> None:
        you.keep([me.send("fx/you", HELLO).id])
        assert watcher(office, "true").arrivals() == []

    def test_critical_then_urgent_then_normal_oldest_first_within_each(self, office: PostOffice, me: Mail, you: Mail) -> None:
        normal   = me.send("fx/you", HELLO)
        urgent   = me.send("fx/you", replace(HELLO, priority=Priority.URGENT))
        critical = you.send("fx/me", replace(HELLO, priority=Priority.CRITICAL))
        older    = me.send("fx/you", replace(HELLO, priority=Priority.URGENT))

        ids = [arrival.id for arrival in watcher(office, "true").arrivals()]
        assert ids == [critical.id, *sorted([urgent.id, older.id]), normal.id]

    def test_an_unreadable_message_runs_as_normal(self, office: PostOffice, you: Mail, caplog: pytest.LogCaptureFixture) -> None:
        (you.mailbox.inbox / "x-1.md").write_text("no envelope", encoding="utf-8")

        assert [arrival.priority for arrival in watcher(office, "true").arrivals()] == [Priority.NORMAL]
        assert "x-1 in fx/you can't be read, so it runs as normal" in caplog.text

    def test_a_message_gone_before_it_is_read_is_skipped(self, office: PostOffice, you: Mail, monkeypatch: pytest.MonkeyPatch) -> None:
        (you.mailbox.inbox / "x-1.md").write_text("no envelope", encoding="utf-8")
        monkeypatch.setattr(Path, "read_bytes", lambda self: (_ for _ in ()).throw(FileNotFoundError(self)))

        assert watcher(office, "true").arrivals() == []

    def test_aliases_are_skipped_and_new_mailboxes_found(self, office: PostOffice, me: Mail, tmp_path: Path) -> None:
        alias(office.mailboxes, "fx/old", me.mailbox)
        watch = watcher(office, "true")
        assert watch.arrivals() == []

        later = mail_of(office, tmp_path, "fx/later")
        sent  = me.send("fx/later", HELLO)
        assert [(arrival.address, arrival.id) for arrival in watch.arrivals()] == [(later.mailbox.address, sent.id)]

    def test_an_inbox_that_cant_be_listed_keeps_what_was_seen_and_warns_once(self, office: PostOffice, me: Mail, you: Mail, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
        caplog.set_level(logging.INFO)
        me.send("fx/you", HELLO)
        watch   = watcher(office, "true")
        real    = os.scandir
        refused = True

        def refusing(path: Path) -> Iterator[os.DirEntry[str]]:
            if refused and Path(path) == you.mailbox.inbox:
                raise PermissionError(path)

            return real(path)

        assert len(watch.arrivals()) == 1

        monkeypatch.setattr("os.scandir", refusing)
        assert watch.arrivals() == []
        assert watch.arrivals() == []
        assert caplog.text.count("can't be listed") == 1

        refused = False
        assert watch.arrivals() == []
        assert "can be listed again" in caplog.text


class TestRun:
    def test_the_command_gets_the_address_id_priority_and_path(self, office: PostOffice, me: Mail, you: Mail, record: Path) -> None:
        sent  = me.send("fx/you", replace(HELLO, priority=Priority.URGENT))
        watch = watcher(office, recorder(record))

        for arrival in watch.arrivals():
            watch.run(arrival)

        assert record.read_text(encoding="utf-8") == f"fx/you {sent.id} urgent {you.mailbox.inbox / sent.id}.md\n"

    @pytest.mark.parametrize(("command", "logged"), [
        ("false",                                                        "exited 1"),
        (shlex.join([sys.executable, "-c", "import time; time.sleep(5)"]), "ran past 0.2s and was stopped"),
        ("/nowhere/at/all",                                              "can't be run"),
    ])
    def test_a_failure_is_logged_and_not_retried(self, office: PostOffice, me: Mail, you: Mail, command: str, logged: str, caplog: pytest.LogCaptureFixture) -> None:
        me.send("fx/you", HELLO)
        watch = watcher(office, command, watch_timeout=0.2)

        for arrival in watch.arrivals():
            watch.run(arrival)

        assert logged in caplog.text
        assert watch.arrivals() == []

    def test_a_timeout_stops_what_the_command_started(self, office: PostOffice, me: Mail, you: Mail, record: Path) -> None:
        me.send("fx/you", HELLO)
        late  = shlex.join([sys.executable, "-c", f"import time; time.sleep(1); open({str(record)!r}, 'w')"])
        start = f"import subprocess, time; subprocess.Popen({late!r}, shell=True); time.sleep(5)"
        watch = watcher(office, shlex.join([sys.executable, "-c", start]), watch_timeout=0.3)

        for arrival in watch.arrivals():
            watch.run(arrival)

        time.sleep(1.5)
        assert not record.exists()

    def test_an_empty_command_is_refused(self, office: PostOffice) -> None:
        with pytest.raises(WatchError, match="--run needs a command"):
            watcher(office, "  ")


class TestWatch:
    def test_it_runs_each_arrival_until_stopped(self, office: PostOffice, me: Mail, you: Mail, record: Path, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.DEBUG)
        first = me.send("fx/you", HELLO)
        watch = watcher(office, recorder(record), watch_interval=0.01)
        stop  = threading.Event()
        loop  = threading.Thread(target=watch.watch, args=(stop,))
        loop.start()

        try:
            wait_for(lambda: record.exists())
            second = you.send("fx/me", HELLO)
            wait_for(lambda: second.id in record.read_text(encoding="utf-8"))

        finally:
            stop.set()
            loop.join(5)

        assert [line.split()[1] for line in record.read_text(encoding="utf-8").splitlines()] == [first.id, second.id]
        assert f"watching {office.root}" in caplog.text
        assert f"stopped watching {office.root}" in caplog.text
        assert "running " in caplog.text

    def test_a_stop_during_a_pass_ends_it_after_the_command_in_hand(self, office: PostOffice, me: Mail, you: Mail, record: Path) -> None:
        me.send("fx/you", HELLO)
        me.send("fx/you", HELLO)
        stop  = threading.Event()
        watch = watcher(office, "true")
        real  = watch.run

        def run_then_stop(arrival: Arrival) -> None:
            real(arrival)
            record.write_text(arrival.id, encoding="utf-8")
            stop.set()

        watch.run = run_then_stop  # type: ignore[method-assign]
        watch.watch(stop)

        assert record.read_text(encoding="utf-8") == min(you.check(), key=lambda item: item.id).id


class TestLock:
    def test_a_second_watcher_is_refused(self, office: PostOffice) -> None:
        with watch_lock(office), pytest.raises(WatchError, match="another watch is running"), watch_lock(office):
            pass

    def test_the_lock_is_free_again_after(self, office: PostOffice) -> None:
        with watch_lock(office):
            pass

        with watch_lock(office):
            pass


def wait_for(condition: Callable[[], bool], seconds: float = 5) -> None:
    done = threading.Event()

    for _ in range(int(seconds * 100)):
        if condition():
            return

        done.wait(0.01)

    raise AssertionError("timed out")
