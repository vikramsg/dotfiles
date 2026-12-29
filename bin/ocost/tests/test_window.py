import json
import subprocess
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from ocost.window import Window


@pytest.mark.parametrize("days", [1, 7, 30])
def test_positive_days_are_rolling_periods(days: int) -> None:
    # GIVEN
    now = 1788615906.578

    # WHEN
    window = Window.for_days(days, now=now)

    # THEN
    assert window.end_ms == int(now * 1000)
    assert window.end_ms - window.start_ms == timedelta(days=days) / timedelta(milliseconds=1)


@pytest.mark.parametrize("days", [None, 999999])
def test_all_time_and_large_windows_start_at_epoch(days: int | None) -> None:
    # GIVEN
    now = 1788615906.578

    # WHEN
    window = Window.for_days(days, now=now)

    # THEN
    assert window.start_ms == 0
    assert window.end_ms == int(now * 1000)


@pytest.mark.parametrize(
    ("timezone", "date"),
    [
        ("UTC", "2026-09-05T15:00:00"),
        ("Asia/Kolkata", "2026-09-05T15:00:00"),
        ("America/Los_Angeles", "2026-03-08T15:00:00"),
        ("America/Los_Angeles", "2026-11-01T15:00:00"),
    ],
)
def test_today_starts_at_midnight_including_dst_transition(timezone: str, date: str) -> None:
    # GIVEN
    zone = ZoneInfo(timezone)
    instant = datetime.fromisoformat(date).replace(tzinfo=zone)

    # WHEN
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import json,sys; from ocost.window import Window; "
                "print(json.dumps(Window.for_days(0, now=float(sys.argv[1])).params()))"
            ),
            str(instant.timestamp()),
        ],
        env={"TZ": timezone},
        text=True,
        capture_output=True,
        check=True,
    )
    # THEN
    expected = instant.replace(hour=0, minute=0, second=0, microsecond=0)
    assert json.loads(result.stdout) == {
        "from": str(int(expected.timestamp() * 1000)),
        "to": str(int(instant.timestamp() * 1000)),
    }
