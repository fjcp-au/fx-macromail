from pathlib import Path

import pytest

from conftest import envelope_text

from fx_macromail.envelope import Envelope, EnvelopeError


EXAMPLES = Path(__file__).parent.parent / "examples"


def test_the_example_messages_parse() -> None:
    request = Envelope.from_bytes((EXAMPLES / "20261031091422-macs-miha.md").read_bytes())
    reply   = Envelope.from_bytes((EXAMPLES / "20261031094458-miha-macs.md").read_bytes())

    assert request == Envelope(sender="macs", recipient="miha", created="2026-10-31 09:14:22+00:00", subject="Please summarise the backlog")
    assert reply   == Envelope(sender="miha", recipient="macs", created="2026-10-31 09:44:58+00:00", in_reply_to="20261031091422-macs-miha.md", thread_length=2, subject="Backlog summary")


def test_parses_padded_fields() -> None:
    envelope = Envelope.from_text(envelope_text("mica", "macs", created="2026-10-31T09:44:58+11:00"))
    assert envelope == Envelope(sender="mica", recipient="macs", created="2026-10-31T09:44:58+11:00")


def test_extra_fields_blank_lines_quotes_and_a_bom() -> None:
    data = '\ufeff---\nfrom: "mica"\n\nto:   \'macs\'\ncreated: 2026-10-31\nsubject: a: b\n---  \nbody\n---\n'.encode()
    assert Envelope.from_bytes(data) == Envelope(sender="mica", recipient="macs", created="2026-10-31")


@pytest.mark.parametrize(("text", "message"), [
    ("",                                         "no front matter"),
    ("hello\n---\nfrom: mica\n---\n",            "no front matter"),
    ("---\nfrom: mica\n",                        "no closing ---"),
    ("---\nfrom mica\n---\n",                    "not a flat key: value line: 'from mica'"),
    ("---\n: mica\n---\n",                       "not a flat key: value line"),
    ("---\nfrom: mica\n---\n",                   "missing to, created"),
    ("---\nfrom: mica\nto:\ncreated: x\n---\n",  "missing to"),
    ('---\nfrom: ""\nto: macs\ncreated: x\n---\n', "missing from"),
    ("---\nfrom: mica\nto: b\nto: c\ncreated: x\n---\n", "to appears more than once"),
    ("---\nfrom: mica\nto: b\nfrom: mica\ncreated: x\n---\n", "from appears more than once"),
])
def test_bad_envelopes(text: str, message: str) -> None:
    with pytest.raises(EnvelopeError, match=message):
        Envelope.from_text(text)


def test_not_utf8() -> None:
    with pytest.raises(EnvelopeError, match="not UTF-8"):
        Envelope.from_bytes(b"---\nfrom: \xff\n---\n")


def test_the_subject_is_the_first_non_empty_h1() -> None:
    text = "---\nfrom: a\nto: b\ncreated: c\n---\n\n#not a heading\n## H2\n# \n#  The subject  \n# Another\n"
    assert Envelope.from_text(text).subject == "The subject"


def test_a_message_may_have_no_subject() -> None:
    assert Envelope.from_text(envelope_text("mica", "macs")).subject is None


def test_a_heading_in_the_front_matter_is_not_the_subject() -> None:
    assert Envelope.from_text("---\nfrom: a\nto: b\ncreated: c\n---\nbody\n").subject is None


@pytest.mark.parametrize(("value", "length"), [("", 1), ("1", 1), ("10", 10), ("12", 12)])
def test_the_thread_length(value: str, length: int) -> None:
    assert Envelope.from_text(f"---\nfrom: a\nto: b\ncreated: c\nthread-length: {value}\n---\n").thread_length == length


@pytest.mark.parametrize("value", ["0", "-1", "two", "1.5", "\u00b2"])
def test_a_bad_thread_length(value: str) -> None:
    with pytest.raises(EnvelopeError, match="thread-length must be a whole number from 1"):
        Envelope.from_text(f"---\nfrom: a\nto: b\ncreated: c\nthread-length: {value}\n---\n")


def test_in_reply_to() -> None:
    assert Envelope.from_text("---\nfrom: a\nto: b\ncreated: c\nin-reply-to: x.md\n---\n").in_reply_to == "x.md"


def test_the_conversations() -> None:
    text     = "---\nfrom: mica\nto: macs\ncreated: 2026-11-06\nfrom-conversation: one\nto-conversation:   two\n---\n"
    envelope = Envelope.from_text(text)
    assert (envelope.from_conversation, envelope.to_conversation) == ("one", "two")


def test_no_conversations() -> None:
    envelope = Envelope.from_text("---\nfrom: mica\nto: macs\ncreated: 2026-11-06\nfrom-conversation:\n---\n")
    assert (envelope.from_conversation, envelope.to_conversation) == (None, None)
