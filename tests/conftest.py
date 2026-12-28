"""
Shared fixtures: real microspaces with mail in temporary directories, a recorder for the messages the mover emits, and a home directory of the tests' own.
"""

import json
import logging
import pwd

from collections.abc import Iterator
from dataclasses     import dataclass, field
from pathlib         import Path
from types           import SimpleNamespace

import pytest

from fx_macromail            import macrospace, routing
from fx_macromail.config     import CONFIG_VERSION, CONVERSATION_PATTERN, MACROSPACE_FORMAT, MICROSPACE_FORMAT
from fx_macromail.microbox   import Microbox
from fx_macromail.protocol   import MicroboxStatus, Microboxes, Message
from fx_macromail.scanner    import Mover



CONVOS_DIR        = Path(".microspace", "convos")
AGENTS_DIR        = Path(".microspace", "agents")
CREATED           = "2026-10-31T09:44:58+11:00"
MICROSPACE_HEADER = f'format  = "{MICROSPACE_FORMAT}"\nversion = {CONFIG_VERSION}\n'
MACROSPACE_HEADER = f'format  = "{MACROSPACE_FORMAT}"\nversion = {CONFIG_VERSION}\n'


def envelope_text(sender: str, to: str, *, created: str = CREATED, body: str = "Hello.\n") -> str:
    return f"---\nfrom:    {sender}\nto:      {to}\ncreated: {created}\n---\n\n{body}"


@dataclass
class Recorder:
    messages: list[Message] = field(default_factory=list)

    def __call__(self, message: Message) -> None:
        self.messages.append(message)

    def of[M: Message](self, kind: type[M]) -> list[M]:
        return [message for message in self.messages if isinstance(message, kind)]

    def last_report(self) -> list[MicroboxStatus]:
        return self.of(Microboxes)[-1].microboxes


@dataclass(frozen=True)
class Space:
    root: Path

    @property
    def path(self) -> str:
        return str(self.root)

    @property
    def microbox(self) -> Microbox:
        return Microbox(self.root)

    def post(self, name: str, text: str) -> Path:
        message = self.microbox.outbox / name
        message.write_text(text, encoding="utf-8")
        return message

    def names(self, folder: Path) -> list[str]:
        return sorted(path.name for path in folder.iterdir())


@dataclass(frozen=True)
class Spaces:
    directory: Path

    def new(self, name: str, address: str | None = None) -> Space:
        root = self.directory / name
        (root / ".microspace").mkdir(parents=True)

        if address is not None:
            Microbox(root).init(address)

        return Space(root)


@pytest.fixture(autouse=True)
def home(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    return home


@pytest.fixture(autouse=True)
def account_home(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """
    The home the password database names, apart from `HOME`, so no real Red Alert record reaches a test.
    """

    home = tmp_path_factory.mktemp("account")
    monkeypatch.setattr(pwd, "getpwuid", lambda uid: SimpleNamespace(pw_dir=str(home)))
    return home


@pytest.fixture(autouse=True)
def hermetic(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Only the tests' own macrospaces count, so a real `.macrospace/` above the temporary directories can't change a walk; and no harness conversation leaks in.
    """

    base   = tmp_path_factory.getbasetemp()
    actual = macrospace.is_macrospace
    monkeypatch.setattr(macrospace, "is_macrospace", lambda directory: directory.is_relative_to(base) and actual(directory))
    monkeypatch.delenv("MICA_CONVERSATION", raising=False)
    monkeypatch.delenv("MICA_AGENT", raising=False)
    monkeypatch.delenv("FX_AGENTS_MICROAGENT_ID", raising=False)
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.setattr(routing, "ask_mica", fake_mica)


@pytest.fixture(autouse=True)
def package_log() -> Iterator[None]:
    """
    A test that starts the log (`run`) leaves no handler on the package's logger for the next.
    """

    yield
    logger = logging.getLogger("fx_macromail")

    for handler in [handler for handler in logger.handlers if not isinstance(handler, logging.NullHandler)]:
        logger.removeHandler(handler)
        handler.close()

    logger.setLevel(logging.NOTSET)
    logger.propagate = True


def fake_mica(root: Path) -> str:
    """
    What `fx-microharness --list-convos --json` prints for a microspace whose `.microspace/agents/`, else `.microspace/convos/`, holds the live conversations: one directory each, `z_archive` aside.
    """

    store = root / AGENTS_DIR if (root / AGENTS_DIR).is_dir() else root / CONVOS_DIR

    try:
        ids = sorted(entry.name for entry in store.iterdir() if entry.name != routing.ARCHIVED_CONVOS and CONVERSATION_PATTERN.fullmatch(entry.name) and entry.is_dir())

    except OSError:
        ids = []

    return json.dumps([listed(id, ids) for id in ids])


def listed(id: str, ids: list[str]) -> dict[str, str | None]:
    """
    One conversation as MICA lists it: its slug, else the six digits of its time if no other has them, else its stamp, is how it is shown.
    """

    stamp = routing.key_of(id)
    slug  = id[len(stamp) + 1:] or None if stamp != id else None
    time  = routing.TIME_PATTERN.fullmatch(stamp)
    times = [m.group(1) for other in ids if (m := routing.TIME_PATTERN.fullmatch(routing.key_of(other)))]
    short = slug or (time.group(1) if time and times.count(time.group(1)) == 1 else stamp)

    return {"id": id, "stamp": stamp, "slug": slug, "short": short}


def make_macrospace(root: Path, exclude: str = '[".*", "__*", "node_modules", "target"]') -> Path:
    config = root / ".macrospace" / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(f'{MACROSPACE_HEADER}exclude = {exclude}\n', encoding="utf-8")
    return config


def microspace_config(body: str = "") -> str:
    """
    A version 2 microspace config's text, with the body after its header.
    """

    return f"{MICROSPACE_HEADER}{body}"


def write_config(space: Space, body: str, local: bool = False) -> Path:
    path = space.microbox.local_config_path if local else space.microbox.config_path
    path.write_text(microspace_config(body), encoding="utf-8")
    return path


@pytest.fixture
def spaces(tmp_path: Path) -> Spaces:
    return Spaces(tmp_path)


@pytest.fixture
def recorder() -> Recorder:
    return Recorder()


@pytest.fixture
def mover(recorder: Recorder) -> Iterator[Mover]:
    mover = Mover(recorder)
    yield mover
    mover.close()
