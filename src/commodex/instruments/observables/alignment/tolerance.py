"""Maximum timestamp difference and directional tolerance rules (Section 38.3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .types import _non_negative_timedelta, _req_utc

__all__ = (
    "TimestampTolerance",
    "is_within_tolerance",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TimestampTolerance:
    """Explicit maximum timestamp difference specification.

    By default ``allow_future=False``, preventing alignment from selecting an
    observation whose timestamp lies strictly after the target timestamp unless
    explicitly authorised.
    """

    max_backward: timedelta | None = None
    max_forward: timedelta | None = None
    max_absolute: timedelta | None = None
    allow_future: bool = False

    def __post_init__(self) -> None:
        if self.max_backward is not None:
            object.__setattr__(self, "max_backward", _non_negative_timedelta(self.max_backward, "max_backward"))
        if self.max_forward is not None:
            object.__setattr__(self, "max_forward", _non_negative_timedelta(self.max_forward, "max_forward"))
        if self.max_absolute is not None:
            object.__setattr__(self, "max_absolute", _non_negative_timedelta(self.max_absolute, "max_absolute"))
        if not isinstance(self.allow_future, bool):
            raise TypeError("allow_future must be a bool")


def is_within_tolerance(
    target_timestamp: datetime,
    observation_timestamp: datetime,
    tolerance: TimestampTolerance | None,
) -> bool:
    """Check whether ``observation_timestamp`` is within ``tolerance`` of ``target_timestamp``."""
    t_utc = _req_utc(target_timestamp, "target_timestamp")
    o_utc = _req_utc(observation_timestamp, "observation_timestamp")
    diff = o_utc - t_utc  # negative = observation precedes target; positive = observation follows target

    if tolerance is None:
        return True

    if diff > timedelta(0) and not tolerance.allow_future:
        return False

    if tolerance.max_absolute is not None and abs(diff) > tolerance.max_absolute:
        return False

    if diff < timedelta(0) and tolerance.max_backward is not None and (-diff) > tolerance.max_backward:
        return False

    if diff > timedelta(0) and tolerance.max_forward is not None and diff > tolerance.max_forward:
        return False

    return True
