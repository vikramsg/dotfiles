"""Translate day selection into one fixed API time range."""

from datetime import UTC, datetime, time
from typing import ClassVar

from pydantic import BaseModel


class Window(BaseModel, frozen=True):
    """A fixed request range in Unix milliseconds and its display label."""

    MAX_DAYS: ClassVar[int] = 999999
    start_ms: int
    end_ms: int
    label: str

    @classmethod
    def for_days(cls, days: int | None, *, now: float) -> Window:
        """Use all history for None, local midnight for zero, or a rolling window."""
        end = int(now * 1000)
        if days is None:
            return cls(start_ms=0, end_ms=end, label="All time")
        if not 0 <= days <= cls.MAX_DAYS:
            raise ValueError(f"days must be between 0 and {cls.MAX_DAYS}")
        if days == 0:
            day = datetime.fromtimestamp(now, UTC).astimezone().date()
            # A naive local midnight lets timestamp() resolve the offset at midnight.
            midnight = datetime.combine(day, time.min)
            return cls(start_ms=int(midnight.timestamp() * 1000), end_ms=end, label="Today · local midnight onward")
        return cls(start_ms=max(0, end - days * 86400000), end_ms=end, label=f"Last {days} days · rolling 24 hours")

    def params(self) -> dict[str, str]:
        """Encode the millisecond bounds as OpenCode query parameters."""
        return {"from": str(self.start_ms), "to": str(self.end_ms)}
