"""
Shared fixtures: a home folder of the tests' own with no XDG folders set and the shipped user config in place, Melbourne as the local time zone, a ready post office,
and the package's log handlers removed after each test.
"""

import logging
import os
import time

from collections.abc import Iterator
from pathlib         import Path

import pytest

from fx_macromail.log        import PACKAGE
from fx_macromail.postoffice import PostOffice, Source
from fx_macromail.userconfig import init_user_config


@pytest.fixture(autouse=True)
def home(tmp_path_factory: pytest.TempPathFactory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.chdir(tmp_path)
    init_user_config()
    return home


@pytest.fixture(autouse=True)
def local_zone() -> Iterator[None]:
    """
    Times shown to people are local, so every test runs in one zone, whatever the machine's.
    """

    before           = os.environ.get("TZ")
    os.environ["TZ"] = "Australia/Melbourne"
    time.tzset()
    yield

    if before is None:
        del os.environ["TZ"]
    else:
        os.environ["TZ"] = before

    time.tzset()


@pytest.fixture(autouse=True)
def package_log() -> Iterator[None]:
    """
    A test that starts the log leaves no handler on the package's logger for the next.
    """

    yield
    logger = logging.getLogger(PACKAGE)

    for handler in [handler for handler in logger.handlers if not isinstance(handler, logging.NullHandler)]:
        logger.removeHandler(handler)
        handler.close()

    logger.setLevel(logging.NOTSET)
    logger.propagate = True


@pytest.fixture
def office(tmp_path: Path) -> PostOffice:
    office = PostOffice(tmp_path / "postoffice", Source.OPTION)
    office.init()
    return office


@pytest.fixture
def mailboxes(office: PostOffice) -> Path:
    return office.mailboxes
