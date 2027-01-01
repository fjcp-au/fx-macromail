"""
The envelope: its flat keys, the priority, the marks, and the subject.
"""

import pytest

from fx_macromail.envelope import NO_SUBJECT, Envelope, EnvelopeError, Priority, split


def envelope(*lines: str, body: str = "# Hello\n\nText.\n") -> str:
    return "---\nfrom: a\nto: b\ncreated: 2027-01-02T00:18:46+00:00\n" + "".join(f"{line}\n" for line in lines) + f"---\n\n{body}"


class TestRead:
    def test_the_required_keys_and_the_subject_are_read(self) -> None:
        read = Envelope.from_text(envelope())
        assert (read.sender, read.recipient, read.created, read.subject) == ("a", "b", "2027-01-02T00:18:46+00:00", "Hello")

    def test_the_defaults_when_keys_are_absent(self) -> None:
        read = Envelope.from_text(envelope(body="no heading\n"))
        assert (read.priority, read.no_reply_needed, read.kept, read.cc, read.copy_of, read.in_reply_to, read.thread_length, read.subject) == (Priority.NORMAL, False, False, (), None, None, 1, NO_SUBJECT)

    def test_every_key_is_read(self) -> None:
        read = Envelope.from_text(envelope("priority: URGENT", "no-reply-needed: true", "kept: True", "cc: c, d,", "copy-of: b", "in-reply-to: x", "thread-length: 3", "extra: 'kept'"))
        assert (read.priority, read.no_reply_needed, read.kept, read.cc, read.copy_of, read.in_reply_to, read.thread_length) == (Priority.URGENT, True, True, ("c", "d"), "b", "x", 3)

    @pytest.mark.parametrize(("value", "priority"), [("critical", Priority.CRITICAL), ("urgent", Priority.URGENT), ("low", Priority.NORMAL), ("", Priority.NORMAL)])
    def test_only_critical_and_urgent_are_special(self, value: str, priority: Priority) -> None:
        assert Envelope.from_text(envelope(f"priority: {value}")).priority == priority

    def test_quotes_padding_blank_lines_and_a_bom_are_fine(self) -> None:
        read = Envelope.from_bytes(b'\xef\xbb\xbf---\nfrom:    "a"\n\nto: \'b\'\ncreated: x\n---\n')
        assert (read.sender, read.recipient) == ("a", "b")

    @pytest.mark.parametrize(("text", "message"), [
        ("from: a\n",                                   "no front matter"),
        ("",                                            "no front matter"),
        ("---\nfrom: a\n",                              "no closing"),
        ("---\nfrom: a\nto: b\n---\n",                  "missing created"),
        ("---\nfrom: a\nfrom: b\n---\n",                "from appears more than once"),
        ("---\njust text\n---\n",                       "not a flat key"),
        ("---\n: x\n---\n",                             "not a flat key"),
        (envelope("thread-length: 0"),                  "thread-length must be"),
        (envelope("thread-length: x"),                  "thread-length must be"),
    ])
    def test_a_bad_envelope_is_refused(self, text: str, message: str) -> None:
        with pytest.raises(EnvelopeError, match=message):
            Envelope.from_text(text)

    def test_bytes_that_are_not_utf8_are_refused(self) -> None:
        with pytest.raises(EnvelopeError, match="not UTF-8"):
            Envelope.from_bytes(b"\xff")


class TestSplit:
    def test_it_splits_at_the_closing_fence(self) -> None:
        head, body = split("---\nfrom: a\n---\n\nText\n")
        assert (head, body) == (["---\n", "from: a\n", "---\n"], ["\n", "Text\n"])
