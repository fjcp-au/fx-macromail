"""
The mover's confined handles on a microbox's mail folders: each step below `.microspace/` is opened by descriptor with O_NOFOLLOW, so a link an agent planted is refused,
and every file in a folder is read, created, linked and renamed relative to its handle, never by path.
"""

import errno
import fnmatch
import os
import stat

from collections.abc import Iterator
from contextlib      import contextmanager, suppress
from pathlib         import Path


FOLDER_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
READ_FLAGS   = os.O_RDONLY | os.O_NOFOLLOW  | os.O_NONBLOCK | os.O_CLOEXEC
CREATE_FLAGS = os.O_WRONLY | os.O_CREAT     | os.O_EXCL     | os.O_NOFOLLOW | os.O_CLOEXEC
LINK_ERRORS  = (errno.ELOOP, errno.ENOTDIR)
CREATE_MODE  = 0o666


class LinkedFolderError(OSError):
    """
    A folder on the way to a mail folder is a link; the message says which.
    """

    def __init__(self, path: Path) -> None:
        super().__init__(errno.ELOOP, f"{path} is a link")
        self.path = path


@contextmanager
def folder(space: Path, *names: str) -> Iterator[int]:
    """
    A handle on the folder below `space` (a microspace's `.microspace/`, which agents cannot write) that the names lead to.
    `space` itself may be reached through links, since the walk starts at its real path; no name below it may be a link.
    """

    fd = open_below(space, *names)

    try:
        yield fd

    finally:
        os.close(fd)


def open_below(space: Path, *names: str) -> int:
    """
    The caller closes the descriptor; raises LinkedFolderError for a link in a name, and the OSError for a name that is missing or not a folder.
    """

    here = space.resolve()
    fd   = os.open(here, FOLDER_FLAGS)

    try:
        for name in names:
            here = here / name

            try:
                child = os.open(name, FOLDER_FLAGS, dir_fd=fd)

            except OSError as error:
                if error.errno in LINK_ERRORS and _is_link(fd, name):
                    raise LinkedFolderError(here) from None

                raise

            os.close(fd)
            fd = child

    except BaseException:
        os.close(fd)
        raise

    return fd


def read_file(folder_fd: int, name: str, *, sole_link: bool = False) -> bytes:
    """
    Raises FileNotFoundError if there is no such file, and an OSError for a link or anything but a regular file; with `sole_link`, also for a file with a second hard link, which O_NOFOLLOW does not stop.
    """

    fd = os.open(name, READ_FLAGS, dir_fd=folder_fd)

    with os.fdopen(fd, "rb") as file:
        status = os.fstat(file.fileno())

        if not stat.S_ISREG(status.st_mode):
            raise OSError(errno.EINVAL, f"{name} is not a regular file")

        if sole_link and status.st_nlink != 1:
            raise OSError(errno.EMLINK, f"{name} has more than one hard link")

        return file.read()


def create_new(folder_fd: int, name: str, data: bytes) -> None:
    """
    Writes to a dot-named part file first and links it into place, so the name appears whole or not at all; raises FileExistsError rather than overwrite.
    """

    part = f".{name}.{os.getpid()}.part"
    _unlink(folder_fd, part)

    with os.fdopen(os.open(part, CREATE_FLAGS, CREATE_MODE, dir_fd=folder_fd), "wb") as file:
        try:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
            os.link(part, name, src_dir_fd=folder_fd, dst_dir_fd=folder_fd, follow_symlinks=False)

        finally:
            _unlink(folder_fd, part)


def move(source_fd: int, target_fd: int, name: str) -> None:
    os.rename(name, name, src_dir_fd=source_fd, dst_dir_fd=target_fd)


def sweep_parts(folder_fd: int, pattern: str, older_than: float) -> None:
    """
    Removes the part files whose modification time is before `older_than`; one that vanishes or can't be removed is passed over.
    """

    with os.scandir(folder_fd) as entries:
        names = sorted(entry.name for entry in entries if fnmatch.fnmatchcase(entry.name, pattern))

    for name in names:
        with suppress(OSError):
            if os.stat(name, dir_fd=folder_fd, follow_symlinks=False).st_mtime < older_than:
                os.unlink(name, dir_fd=folder_fd)


def _unlink(folder_fd: int, name: str) -> None:
    with suppress(FileNotFoundError):
        os.unlink(name, dir_fd=folder_fd)


def _is_link(folder_fd: int, name: str) -> bool:
    try:
        return stat.S_ISLNK(os.lstat(name, dir_fd=folder_fd).st_mode)

    except OSError:
        return False
