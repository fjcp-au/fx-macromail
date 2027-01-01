"""
Times given on the command line (a date-time with offset, or a duration from now) and times shown to people (local).
"""

import re

from datetime import UTC, datetime, timedelta


DURATION = re.compile(r"([0-9]+)([smh])")
UNITS    = {"s": 1, "m": 60, "h": 3600}


class TimeError(Exception): ...  # pragma: no branch


def parse_when(text: str, now: datetime, *, forward: bool) -> datetime:
    """
    An ISO 8601 date-time with offset, or a duration such as `90s`, `10m` or `2h`, counted forward from now, or back.
    """

    if match := DURATION.fullmatch(text):
        try:
            delta = timedelta(seconds=int(match[1]) * UNITS[match[2]])
            return now + delta if forward else now - delta

        except OverflowError:
            raise TimeError(f"{text!r} is too far from now") from None

    try:
        moment = datetime.fromisoformat(text)

    except ValueError:
        raise TimeError(f"{text!r} is neither a date-time with offset nor a duration such as 90s, 10m or 2h") from None

    if moment.tzinfo is None:
        raise TimeError(f"{text!r} has no offset")

    return moment


def moment_of(created: str) -> datetime | None:
    """
    An envelope's `created` as a time, UTC if it has no offset, or None if it isn't a date-time.
    """

    try:
        moment = datetime.fromisoformat(created)

    except ValueError:
        return None

    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def shown(moment: datetime, now: datetime) -> str:
    """
    The moment in local time: the time alone when it falls today, else the date too.
    """

    local = moment.astimezone()
    return local.strftime("%H:%M") if local.date() == now.astimezone().date() else local.strftime("%Y-%m-%d %H:%M")
