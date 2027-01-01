"""
Presence: writing it, keeping `since` while the state holds, reading it, and what readers say once it expires.
"""

import logging

from datetime import UTC, datetime, timedelta
from pathlib  import Path

import pytest

from fx_macromail.config   import ConfigError
from fx_macromail.identity import Identity
from fx_macromail.mailbox  import Mailbox, register
from fx_macromail.presence import Presence, PresenceError, State, set_presence


NOW   = datetime(2027, 1, 2, 10, 40, tzinfo=UTC)
LATER = NOW + timedelta(hours=1)


@pytest.fixture
def mailbox(mailboxes: Path, tmp_path: Path) -> Mailbox:
    return register(mailboxes, "fx/me", Identity(tmp_path / ".macromail", "fx/me"))


class TestSet:
    def test_it_writes_the_state_since_now_until_then(self, mailbox: Mailbox, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.DEBUG)

        assert set_presence(mailbox, State.IDLE, LATER, NOW) == Presence(State.IDLE, NOW, LATER)
        assert Presence.of(mailbox) == Presence(State.IDLE, NOW, LATER)
        assert 'state   = "idle"' in mailbox.presence_path.read_text(encoding="utf-8")
        assert "presence of fx/me: idle until" in caplog.text

    def test_the_same_state_keeps_its_since(self, mailbox: Mailbox) -> None:
        set_presence(mailbox, State.IDLE, LATER, NOW)
        assert set_presence(mailbox, State.IDLE, LATER + timedelta(hours=1), NOW + timedelta(minutes=5)).since == NOW

    def test_the_same_state_after_an_expiry_starts_a_new_since(self, mailbox: Mailbox) -> None:
        set_presence(mailbox, State.IDLE, LATER, NOW)
        assert set_presence(mailbox, State.IDLE, LATER + timedelta(hours=2), LATER + timedelta(hours=1)).since == LATER + timedelta(hours=1)

    def test_a_new_state_starts_a_new_since(self, mailbox: Mailbox) -> None:
        set_presence(mailbox, State.IDLE, LATER, NOW)
        assert set_presence(mailbox, State.WORKING, LATER, NOW + timedelta(minutes=5)).since == NOW + timedelta(minutes=5)

    def test_an_until_not_in_the_future_is_refused(self, mailbox: Mailbox) -> None:
        with pytest.raises(PresenceError, match="is not in the future"):
            set_presence(mailbox, State.IDLE, NOW, NOW)

        assert not mailbox.presence_path.exists()


class TestRead:
    def test_no_file_is_no_presence(self, mailbox: Mailbox) -> None:
        assert Presence.of(mailbox) is None

    @pytest.mark.parametrize("text", [
        "not toml [",
        'format = "fx-macromail-presence"\nversion = 1\nstate = "asleep"\nsince = 2027-01-02T10:40:00Z\nuntil = 2027-01-02T11:40:00Z\n',
        'format = "fx-macromail-presence"\nversion = 1\nstate = "idle"\nsince = 2027-01-02T10:40:00\nuntil = 2027-01-02T11:40:00Z\n',
    ])
    def test_an_unreadable_file_is_no_presence(self, mailbox: Mailbox, text: str) -> None:
        mailbox.presence_path.write_text(text, encoding="utf-8")
        assert Presence.of(mailbox) is None

    def test_a_state_not_known_is_named(self, mailbox: Mailbox) -> None:
        mailbox.presence_path.write_text('format = "fx-macromail-presence"\nversion = 1\nstate = "asleep"\n', encoding="utf-8")

        with pytest.raises(ConfigError, match="'state' is 'asleep', not one of working, idle, stopped, offline"):
            Presence.from_path(mailbox.presence_path)


class TestWhatReadersSay:
    def test_a_known_presence_gives_its_state_and_times_in_local_time(self) -> None:
        presence = Presence(State.IDLE, NOW, LATER)

        assert presence.known(LATER)
        assert presence.describe(NOW) == "idle since 21:40, until 22:40"

    def test_after_until_it_is_not_known(self) -> None:
        presence = Presence(State.IDLE, NOW, LATER)

        assert not presence.known(LATER + timedelta(seconds=1))
        assert presence.describe(LATER + timedelta(hours=1)) == "presence not known since 22:40 (was idle)"

    @pytest.mark.parametrize("state", [State.WORKING, State.IDLE])
    def test_a_busy_or_idle_recipient_needs_no_note(self, state: State) -> None:
        assert Presence(state, NOW, LATER).note("fx/you", NOW) is None

    @pytest.mark.parametrize("state", [State.STOPPED, State.OFFLINE])
    def test_a_stopped_or_offline_recipient_gets_a_note(self, state: State) -> None:
        assert Presence(state, NOW, LATER).note("fx/you", NOW) == f"note: fx/you is {state} (since 21:40), so a reply may take a while"

    def test_an_expired_presence_gets_a_note(self) -> None:
        note = Presence(State.WORKING, NOW, LATER).note("fx/you", LATER + timedelta(hours=1))
        assert note == "note: fx/you: presence not known since 22:40 (was working), so a reply may take a while"
