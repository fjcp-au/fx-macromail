"""
Edits one table of a TOML file's text, keeping everything else as it was, comments included, since other programs share the file;
the result is checked to mean what it should before anyone writes it.
"""

import re
import tomllib

from typing import Any

from .config import ConfigError


TABLE_HEADER = re.compile(r"\s*(\[\[?)\s*([^\]\s]*)\s*\]\]?\s*(?:#.*)?")


def with_table(text: str, name: str, table: str) -> str:
    """
    The text with the table `[name]` replaced by `table` (its header and keys), added at the end if the text has none, or removed if `table` is empty.
    The comments and blank lines just before the next table stay with it. A ConfigError if the result wouldn't mean the same everywhere else.
    """

    lines = text.splitlines(keepends=True)

    if (start := next((index for index, line in enumerate(lines) if _header(line) == name), None)) is None:
        result = _join(text, table, "")

    else:
        end = next((index for index in range(start + 1, len(lines)) if _header(lines[index]) is not None), len(lines))

        while end > start + 1 and _is_trailing(lines[end - 1]):
            end -= 1

        result = _join("".join(lines[:start]), table, "".join(lines[end:]))

    _check(text, result, name, table)
    return result


def _header(line: str) -> str | None:
    """
    The name of the table the line starts, or `[[name]]` for an array of tables, which is never the table asked for.
    """

    if not (match := TABLE_HEADER.fullmatch(line.rstrip("\n"))):
        return None

    return match[2] if match[1] == "[" else f"[[{match[2]}]]"


def _is_trailing(line: str) -> bool:
    return not (stripped := line.strip()) or stripped.startswith("#")


def _join(*parts: str) -> str:
    """
    The non-empty parts, one blank line apart.
    """

    joined = "\n\n".join(part.strip("\n") for part in parts if part.strip())
    return f"{joined}\n" if joined else ""


def _check(old: str, new: str, name: str, table: str) -> None:
    before, wanted = _data(old), _data(table).get(name)
    refusal        = ConfigError(f"cannot change [{name}] here without changing something else (is it also set with dotted keys, or does it have subtables?): edit it by hand")

    try:
        after = _data(new)

    except ConfigError:
        raise refusal from None

    if _rest(before, name) != _rest(after, name) or after.get(name) != wanted:
        raise refusal


def _data(text: str) -> dict[str, Any]:
    try:
        return tomllib.loads(text)

    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"invalid TOML: {error}") from error


def _rest(data: dict[str, Any], name: str) -> dict[str, Any]:
    return {key: value for key, value in data.items() if key != name}
