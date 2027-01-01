"""
Times on the command line, a date-time with offset or a duration, and times shown in local time.
"""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from fx_macromail.times import TimeError, parse_when, shown


NOW = datetime(2027, 1, 2, 3, 0, tzinfo=UTC)


class TestParseWhen:
    @pytest.mark.parametrize(("text", "delta"), [("90s", timedelta(seconds=90)), ("10m", timedelta(minutes=10)), ("2h", timedelta(hours=2))])
    def test_a_duration_counts_forward_or_back_from_now(self, text: str, delta: timedelta) -> None:
        assert parse_when(text, NOW, forward=True) == NOW + delta
        assert parse_when(text, NOW, forward=False) == NOW - delta

    def test_a_date_time_with_offset_is_taken_as_it_is(self) -> None:
        assert parse_when("2027-01-02T14:00:00+11:00", NOW, forward=True) == datetime(2027, 1, 2, 14, tzinfo=timezone(timedelta(hours=11)))

    def test_a_date_time_without_offset_is_refused(self) -> None:
        with pytest.raises(TimeError, match="has no offset"):
            parse_when("2027-01-02T14:00:00", NOW, forward=True)

    @pytest.mark.parametrize(("text", "forward"), [("99999999999h", True), ("99999999999h", False), ("9" * 30 + "s", True)])
    def test_a_duration_too_far_from_now_is_refused(self, text: str, forward: bool) -> None:
        with pytest.raises(TimeError, match="too far from now"):
            parse_when(text, NOW, forward=forward)

    @pytest.mark.parametrize("text", ["soon", "2d", "-5m", "10 m", ""])
    def test_anything_else_is_refused(self, text: str) -> None:
        with pytest.raises(TimeError, match="neither a date-time with offset nor a duration"):
            parse_when(text, NOW, forward=True)


class TestShown:
    def test_today_is_the_local_time_alone(self) -> None:
        assert shown(datetime(2027, 1, 2, 10, 40, tzinfo=UTC), NOW) == "21:40"

    def test_another_day_has_the_date_too(self) -> None:
        assert shown(datetime(2027, 1, 1, 10, 40, tzinfo=UTC), NOW) == "2027-01-01 21:40"
