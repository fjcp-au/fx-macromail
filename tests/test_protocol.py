import io
import json
import os

from pathlib import Path

import pytest

from fx_macromail.protocol import (
    Bye, CollectDeliver, Delivered, Error, Held, Hello, InboxMessage, LineWriter, MicroboxStatus, Microboxes, Message, ProtocolError, Restart, Withdrawn,
    parse_request,
)


FIXTURES = Path(__file__).parent.parent / "docs" / "protocol-fixtures.jsonl"

MACS  = "/Users/me/Development/fx-agents/scopes/fx-macroscope"
MIHA  = "/Users/me/Development/fx-agents/microagent/fx-microharness"
ID    = "20261031094458-miha-macs.md"
REPLY = "20261106021500-miha-macs.md"

EXAMPLES: list[Message] = [
    Restart(),
    CollectDeliver(),
    Hello("0.1.0", 1, 1.0),
    Microboxes([
        MicroboxStatus(
            path=MACS, address="macs", state="ok", waiting=0, held=0, inbox=2, recipient="2026-11-05-100000+1100", nominated=True,
            inbox_messages=[
                InboxMessage("20261031091422-isos-macs.md"),
                InboxMessage(REPLY, from_conversation="2026-11-06-130102+1100", to_conversation="2026-11-06-120000+1100", urgent=True, subject="Routing agreed", from_agent="miha/130102", to_agent="macs/boss"),
                InboxMessage("20261106030000-miha-macs.md", subject="Back to it", kept=True),
                InboxMessage("20261106040000-miha-macs.md", subject="FYI", low=True),
            ],
        ),
        MicroboxStatus(path=MIHA, address="miha", state="ok", waiting=1, held=1, inbox=0),
        MicroboxStatus(path="/tmp/broken", state="bad-config", detail="no address", waiting=0, held=0, inbox=0),
    ]),
    Delivered(ID, "miha", "macs", f"{MIHA}/.microspace/mail/archive/{ID}", f"{MACS}/.microspace/mail/inbox/{ID}", "2026-10-31T09:45:00+00:00", "Backlog summary", "20261031091422-macs-miha.md"),
    Delivered(
        REPLY, "miha", "macs", f"{MIHA}/.microspace/mail/archive/{REPLY}", f"{MACS}/.microspace/mail/inbox/{REPLY}", "2026-11-06T13:15:00+11:00", "Routing agreed", "20261106020000-macs-miha.md",
        to_microbox       = MACS,
        recipient         = "2026-11-05-100000+1100",
        nominated         = False,
        from_conversation = "2026-11-06-130102+1100",
        to_conversation   = "2026-11-06-120000+1100",
        urgent            = True,
        from_agent        = "miha/130102",
        to_agent          = "macs/boss",
    ),
    Delivered(
        "20261106040000-miha-macs.md", "miha", "macs", f"{MIHA}/.microspace/mail/archive/20261106040000-miha-macs.md", f"{MACS}/.microspace/mail/inbox/20261106040000-miha-macs.md", "2026-11-06T13:20:00+11:00", "FYI", None,
        low = True,
    ),
    Held("20261031100000-miha-isos.md", f"{MIHA}/.microspace/mail/outbox/20261031100000-miha-isos.md", "unknown-address", "no microbox has the address 'isos'", "Front end wants a redraw"),
    Held("20261031100500-miha-macs.md", f"{MIHA}/.microspace/mail/outbox/20261031100500-miha-macs.md", "bad-envelope"),
    Withdrawn("20261031100000-miha-isos.md", f"{MIHA}/.microspace/mail/outbox/20261031100000-miha-isos.md"),
    Error("unknown message type 'frobnicate'"),
    Bye(),
]


def test_fixtures_match_the_code() -> None:
    assert FIXTURES.read_text(encoding="utf-8") == "".join(message.to_line() + "\n" for message in EXAMPLES)


def test_fixtures_cover_every_type() -> None:
    types = {json.loads(line)["type"] for line in FIXTURES.read_text(encoding="utf-8").splitlines()}
    assert types == {cls.type for cls in (Restart, CollectDeliver, Hello, Microboxes, Delivered, Held, Withdrawn, Error, Bye)}


def test_lines_omit_absent_optional_fields_and_spell_from() -> None:
    assert Held("a.md", "/x/a.md", "collision").to_line() == '{"type":"held","id":"a.md","path":"/x/a.md","reason":"collision"}'
    assert '"from":"miha"' in EXAMPLES[4].to_line()


@pytest.mark.parametrize("message", [EXAMPLES[0], EXAMPLES[1]])
def test_requests_round_trip(message: Message) -> None:
    assert parse_request(message.to_line()) == message


def test_requests_ignore_extra_fields() -> None:
    assert parse_request(b'{"type":"restart","extra":1}') == Restart()
    assert parse_request(b'{"type":"collect-deliver","extra":1}') == CollectDeliver()


@pytest.mark.parametrize(("line", "message"), [
    (b"nope",                                              "not JSON"),
    (b"\xff",                                              "not JSON"),
    (b"[1]",                                               "not a JSON object"),
    (b"{}",                                                "no type"),
    (b'{"type":7}',                                        "no type"),
    (b'{"type":"frobnicate"}',                             "unknown message type 'frobnicate'"),
    (b'{"type":"set-microspaces"}',                        "unknown message type 'set-microspaces'"),
    (b'{"type":"scan"}',                                   "unknown message type 'scan'"),
])
def test_bad_requests(line: bytes, message: str) -> None:
    with pytest.raises(ProtocolError, match=message):
        parse_request(line)


def test_line_writer_writes_and_flushes() -> None:
    stream = io.StringIO()
    LineWriter(stream)(Bye())
    assert stream.getvalue() == '{"type":"bye"}\n'


def test_line_writer_goes_quiet_when_the_reader_has_gone() -> None:
    read_fd, write_fd = os.pipe()
    os.close(read_fd)

    with open(write_fd, "w", encoding="utf-8") as stream:
        writer = LineWriter(stream)
        writer(Bye())
        writer(Bye())
        assert writer.broken
