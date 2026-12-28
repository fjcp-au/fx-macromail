import json
import subprocess

from pathlib import Path

import pytest

from conftest import AGENTS_DIR, CONVOS_DIR, fake_mica, listed

from fx_macromail.routing import ARCHIVED_CONVOS, Conversations, ConvoError, Convos, ask_mica, key_of, same, split_target


STAMP   = "2026-11-07-212931+1100"
RENAMED = f"{STAMP}-microprotocol"
TWIN    = "2026-11-08-101010+1100"


@pytest.fixture
def conversations(tmp_path: Path) -> Conversations:
    convos = tmp_path / CONVOS_DIR
    for id in ["one", "two", f"{ARCHIVED_CONVOS}/old", f"{ARCHIVED_CONVOS}/2026-11-01-000000+1100-x", RENAMED, f"{TWIN}-a", f"{TWIN}-b"]:
        (convos / id).mkdir(parents=True)

    for name in ("file", "2026-11-02-000000+1100-file"):
        (convos / name).write_text("", encoding="utf-8")

    return Conversations.of_microspace(tmp_path)


@pytest.mark.parametrize(("id", "key"), [
    (STAMP,                              STAMP),
    (RENAMED,                            STAMP),
    (f"{STAMP}-dev-claude",              STAMP),
    ("2026-11-07-212931-1000-x",         "2026-11-07-212931-1000"),
    (f"{STAMP}x",                        f"{STAMP}x"),
    ("2026-11-07",                       "2026-11-07"),
    ("one",                              "one"),
    (None,                               None),
])
def test_the_key_is_the_stamp_an_id_starts_with_else_the_id(id: str | None, key: str | None) -> None:
    assert key_of(id) == key


def test_same_compares_by_key() -> None:
    assert same(f"{STAMP}-dev-claude", RENAMED)
    assert same(STAMP, RENAMED)
    assert not same(None, None)
    assert not same("one", "two")


@pytest.mark.parametrize("id",   ["one", "two", STAMP, RENAMED, f"{STAMP}-dev-claude"])
def test_a_conversation_with_a_directory_is_live_by_any_name_with_its_stamp(conversations: Conversations, id: str) -> None:
    assert conversations.is_live(id)


@pytest.mark.parametrize("id", [None, "gone", "old", ARCHIVED_CONVOS, "file", "..", f"{ARCHIVED_CONVOS}/old", ".hidden", "2026-11-01-000000+1100", "2026-11-02-000000+1100", TWIN, "2026-11-07"])
def test_an_absent_archived_ambiguous_or_invalid_conversation_is_not_live(conversations: Conversations, id: str | None) -> None:
    assert not conversations.is_live(id)


def test_a_microspace_without_conversations_has_none_live(tmp_path: Path) -> None:
    assert not Conversations.of_microspace(tmp_path).is_live("one")
    assert Conversations.of_microspace(tmp_path).matches("one") == []


@pytest.mark.parametrize(("id", "matches"), [
    ("one",                 ["one"]),
    (STAMP,                 [RENAMED]),
    (f"{STAMP}-dev-claude", [RENAMED]),
    (TWIN,                  [f"{TWIN}-a", f"{TWIN}-b"]),
    (f"{TWIN}-c",           [f"{TWIN}-a", f"{TWIN}-b"]),
    ("2026-11-07",          []),
    (None,                  []),
    ("..",                  []),
])
def test_an_id_matches_the_live_conversations_with_its_key(conversations: Conversations, id: str | None, matches: list[str]) -> None:
    assert conversations.matches(id) == matches
    assert conversations.resolve(id) == (key_of(matches[0]) if len(matches) == 1 else None)


def test_a_listing_whose_ids_are_package_paths_is_matched_on_the_stamp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    items = [
        {"id": "comms.agent",    "stamp": STAMP,                     "slug": "comms", "short": "comms"},
        {"id": "docs/x.md.agent", "stamp": "2026-11-09-101010+1100", "slug": None,    "short": "101010"},
    ]
    conversations = Conversations(tmp_path)
    monkeypatch.setattr(Conversations, "listed", Convos.from_json(json.dumps(items)))

    assert conversations.matches(STAMP) == ["comms.agent"]
    assert conversations.resolve(f"{STAMP}-renamed") == STAMP
    assert conversations.owner("2026-11-09-101010+1100", None) == "2026-11-09-101010+1100"
    assert conversations.is_live(STAMP)
    assert conversations.matches("comms.agent") == ["comms.agent"]
    assert conversations.resolve("comms.agent") == STAMP
    assert conversations.matches("comms") == []
    assert key_of(f"{STAMP}.agent") == STAMP
    assert key_of(f"{STAMP}-renamed.agent") == STAMP


@pytest.mark.parametrize(("to_conversation", "recipient", "owner"), [
    ("one",                 "two",                 "one"),
    ("one",                 None,                  "one"),
    (None,                  "two",                 "two"),
    ("old",                 "two",                 "two"),
    ("gone",                "two",                 "two"),
    ("gone",                "old",                 None),
    (None,                  None,                  None),
    (None,                  f"{STAMP}-dev-claude", STAMP),
    (f"{STAMP}-dev-claude", "two",                 STAMP),
    (TWIN,                  "two",                 "two"),
])
def test_the_owner_is_the_key_of_the_live_to_conversation_else_of_the_live_recipient(conversations: Conversations, to_conversation: str | None, recipient: str | None, owner: str | None) -> None:
    assert conversations.owner(to_conversation, recipient) == owner


MAMA   = "2026-11-07-212456+1100-mama"
TWIN_A = "2026-11-08-101010+1100-twin"
TWIN_B = "2026-11-09-101010+1100"
BARE   = "2026-11-10-070809+1100"


@pytest.fixture
def convos() -> Convos:
    return from_ids([MAMA, TWIN_A, TWIN_B, BARE, "2026-11-11-101010+1100-twin"])


def from_ids(ids: list[str]) -> Convos:
    return Convos.from_json(json.dumps([listed(id, ids) for id in ids]))


def test_conversations_are_as_mica_lists_them(convos: Convos) -> None:
    assert {convo.id: (convo.stamp, convo.slug, convo.short) for convo in convos.items} == {
        MAMA:                         ("2026-11-07-212456+1100", "mama", "mama"),
        TWIN_A:                       ("2026-11-08-101010+1100", "twin", "twin"),
        TWIN_B:                       (TWIN_B,                   None,   TWIN_B),
        BARE:                         (BARE,                     None,   "070809"),
        "2026-11-11-101010+1100-twin": ("2026-11-11-101010+1100", "twin", "twin"),
    }


@pytest.mark.parametrize(("text", "id"), [
    (MAMA,                       MAMA),
    ("2026-11-07-212456+1100",   MAMA),
    ("mama",                     MAMA),
    ("212456",                   MAMA),
    ("070809",                   BARE),
    ("2026-11-07",               MAMA),
    ("2026-11-10-0708",          BARE),
    (TWIN_B,                     TWIN_B),
])
def test_a_name_resolves_by_id_stamp_slug_time_or_prefix(convos: Convos, text: str, id: str) -> None:
    assert convos.resolve(text).id == id


def test_a_stamp_prefix_still_finds_an_agent_whose_id_holds_a_path() -> None:
    path   = "sub/2026-11-07-212456+1100-mama"
    convos = Convos.from_json(json.dumps([
        {"id": path,                    "stamp": "2026-11-07-212456+1100", "slug": "mama",  "short": "mama"},
        {"id": "docs/README.md",        "stamp": "2026-11-08-101010+1100", "slug": "docs/README.md", "short": "docs/README.md"},
    ]))

    assert [convos.resolve(text).id for text in ("2026-11-07-2124", "2026-11-07-212456+1100", "mama", "212456", path, "sub/2026", "docs/README.md", "2026-11-08")] == [
        path, path, path, path, path, path, "docs/README.md", "docs/README.md",
    ]


@pytest.mark.parametrize(("text", "message"), [
    ("twin",   "'twin' names more than one conversation: twin, twin"),
    ("101010", "'101010' names more than one conversation:"),
    ("2026-11", "'2026-11' names more than one conversation:"),
    ("gone",   r"no live conversation 'gone' \(there are: mama, twin, "),
])
def test_a_name_that_fits_none_or_several_is_refused(convos: Convos, text: str, message: str) -> None:
    with pytest.raises(ConvoError, match=message):
        convos.resolve(text)


def test_there_may_be_no_conversations() -> None:
    with pytest.raises(ConvoError, match=r"no live conversation 'x' \(there are none\)"):
        from_ids([]).resolve("x")


class Done:
    def __init__(self, returncode: int, stdout: str, stderr: str = "") -> None:
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


@pytest.mark.parametrize("stores", [[CONVOS_DIR], [AGENTS_DIR], [CONVOS_DIR, AGENTS_DIR]])
def test_the_conversations_are_the_same_in_either_store_layout(tmp_path: Path, stores: list[Path]) -> None:
    for store in stores:
        (tmp_path / store / MAMA).mkdir(parents=True)

    if len(stores) == 2:
        (tmp_path / CONVOS_DIR / TWIN_A).mkdir()

    assert Convos.from_json(fake_mica(tmp_path)).stamps == ["2026-11-07-212456+1100"]


def test_mica_is_asked_for_the_microspaces_conversations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[tuple[list[str], object]] = []

    def run(command: list[str], **kwargs: object) -> Done:
        asked.append((command, kwargs["cwd"]))
        return Done(0, json.dumps([listed(MAMA, [MAMA])]))

    monkeypatch.setattr(subprocess, "run", run)

    assert Convos.from_json(ask_mica(tmp_path)).stamps == ["2026-11-07-212456+1100"]
    assert asked == [(["fx-microharness", "--list-convos", "--json"], tmp_path)]


@pytest.mark.parametrize("fails", [OSError("no such program"), subprocess.TimeoutExpired("fx-microharness", 1)])
def test_mica_that_cannot_run_is_an_error_not_an_empty_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fails: Exception) -> None:
    def run(command: list[str], **kwargs: object) -> Done:
        raise fails

    monkeypatch.setattr(subprocess, "run", run)

    with pytest.raises(ConvoError, match="cannot list the conversations: fx-microharness did not answer"):
        ask_mica(tmp_path)


def test_mica_that_errors_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", lambda command, **kwargs: Done(2, "[]", "no such option\n"))

    with pytest.raises(ConvoError, match="fx-microharness exited 2: no such option"):
        ask_mica(tmp_path)


@pytest.mark.parametrize(("text", "message"), [
    ('{"items": []}',                                                        "not an array"),
    ('"a"',                                                                  "not an array"),
    ("not json",                                                             "not JSON"),
    ('[{"id": "a"}]',                                                        "without an id, stamp, slug and short name"),
    ('[{"id": "a", "stamp": "a", "short": "a"}]',                           "without an id, stamp, slug and short name"),
    ('[{"id": "a", "stamp": "a", "slug": 1, "short": "a"}]',                "without an id, stamp, slug and short name"),
    ('[{"id": "", "stamp": "a", "slug": null, "short": "a"}]',              "without an id, stamp, slug and short name"),
    ('["a"]',                                                                "without an id, stamp, slug and short name"),
])
def test_a_list_that_is_not_what_mica_gives_is_an_error(text: str, message: str) -> None:
    with pytest.raises(ConvoError, match=message):
        Convos.from_json(text)


def test_a_conversation_with_no_slug_has_a_null_one() -> None:
    convos = Convos.from_json('[{"id": "a", "stamp": "a", "slug": null, "short": "a"}, {"id": "b", "stamp": "b", "slug": "", "short": "b"}]')
    assert [convo.slug for convo in convos.items] == [None, None]


@pytest.mark.parametrize(("text", "target"), [
    ("arch",          ("arch", None)),
    ("arch/mama",     ("arch", "mama")),
    ("arch/2026-11-07-212456+1100", ("arch", "2026-11-07-212456+1100")),
    ("arch/docs/README.md",         ("arch", "docs/README.md")),
    ("arch/.zshrc",                  ("arch", ".zshrc")),
    ("arch/.config/a.md",            ("arch", ".config/a.md")),
])
def test_a_target_is_an_address_and_maybe_a_conversation(text: str, target: tuple[str, str | None]) -> None:
    assert split_target(text) == target


@pytest.mark.parametrize("text", ["arch/", "arch/a b", "arch/a\"b", "arch/a\\b", "arch/a\tb"])
def test_a_target_with_a_bad_conversation_is_refused(text: str) -> None:
    with pytest.raises(ConvoError, match="not a conversation name"):
        split_target(text)
