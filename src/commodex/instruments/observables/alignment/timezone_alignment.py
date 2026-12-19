"""Timezone normalisation for cross-market observation timestamps (Section 38)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from .types import AlignableObservation

__all__ = (
    "TimezoneAlignedObservation",
    "align_timezone",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TimezoneAlignedObservation:
    """View of an :class:`AlignableObservation` projected into an explicit IANA timezone."""

    observation: AlignableObservation
    target_timezone: str
    observed_local: datetime
    available_local: datetime | None


def align_timezone(
    observations: Sequence[AlignableObservation],
    *,
    target_timezone: str = "UTC",
) -> tuple[TimezoneAlignedObservation, ...]:
    """Project aware observation timestamps into ``target_timezone`` without altering UTC instants."""
    tz = ZoneInfo(target_timezone)
    out: list[TimezoneAlignedObservation] = []
    for o in observations:
        if not isinstance(o, AlignableObservation):
            raise TypeError("All observations must be AlignableObservation instances")
        out.append(
            TimezoneAlignedObservation(
                observation=o,
                target_timezone=target_timezone,
                observed_local=o.observed_at.astimezone(tz),
                available_local=o.available_at.astimezone(tz) if o.available_at is not None else None,
            )
        )
    return tuple(out)
