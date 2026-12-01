"""Tests for Nova's web agent datetime helper and LangChain tool."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfoNotFoundError

from agents.web.tools import datetime_tool as web_tools
from agents.web.tools import get_current_datetime_str, get_datetime

_WEEKDAYS = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)


def test_default_timezone_format(monkeypatch) -> None:
    monkeypatch.delenv("NOVA_TIMEZONE", raising=False)
    output = get_current_datetime_str()

    assert any(output.startswith(f"{day}, ") for day in _WEEKDAYS)
    assert "(UTC+05:30)" in output
    assert " | ISO: " in output
    assert output.endswith("+05:30")


def test_explicit_utc_timezone() -> None:
    output = get_current_datetime_str(tz_name="UTC")

    assert "UTC (UTC+00:00)" in output
    assert output.endswith("+00:00")


def test_invalid_timezone_falls_back_to_default(monkeypatch) -> None:
    monkeypatch.delenv("NOVA_TIMEZONE", raising=False)
    output = get_current_datetime_str(tz_name="Invalid/Timezone_Name")

    assert "IST (UTC+05:30)" in output
    assert output.endswith("+05:30")


def test_env_var_timezone_is_respected(monkeypatch) -> None:
    monkeypatch.setenv("NOVA_TIMEZONE", "UTC")
    output = get_current_datetime_str()

    assert "UTC (UTC+00:00)" in output
    assert output.endswith("+00:00")


def test_iso_portion_round_trips_through_fromisoformat(monkeypatch) -> None:
    monkeypatch.delenv("NOVA_TIMEZONE", raising=False)
    output = get_current_datetime_str()

    _, iso_part = output.split(" | ISO: ", maxsplit=1)
    parsed = datetime.fromisoformat(iso_part)

    assert parsed.tzinfo is not None
    assert parsed.utcoffset() == timedelta(hours=5, minutes=30)


def test_get_datetime_tool_invokes_with_no_args(monkeypatch) -> None:
    monkeypatch.delenv("NOVA_TIMEZONE", raising=False)
    output = get_datetime.invoke({})

    assert get_datetime.name == "get_datetime"
    assert "(UTC+05:30)" in output
    assert " | ISO: " in output


def test_zoneinfo_failure_falls_back_to_fixed_ist_offset(monkeypatch) -> None:
    monkeypatch.delenv("NOVA_TIMEZONE", raising=False)

    def _always_fail(_name: str):
        raise ZoneInfoNotFoundError("no tzdata available")

    monkeypatch.setattr(web_tools, "ZoneInfo", _always_fail)
    output = get_current_datetime_str()

    assert "IST (UTC+05:30)" in output
    assert output.endswith("+05:30")


def test_directory_like_timezone_name_does_not_raise(monkeypatch) -> None:
    monkeypatch.delenv("NOVA_TIMEZONE", raising=False)
    output = get_current_datetime_str(tz_name="America")

    assert "(UTC+05:30)" in output
    assert output.endswith("+05:30")
