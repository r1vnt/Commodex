"""Expected fixing queries (Section 30.1 & 30.4)."""

from __future__ import annotations

from .fixing_requirement import FixingRequirement
from .fixing_schedule import FixingScheduleBinding
from .fixing_series import FixingSeries

__all__ = (
    "get_expected_fixings",
)


def get_expected_fixings(
    source: FixingSeries | FixingScheduleBinding,
) -> tuple[FixingRequirement, ...]:
    """Return all expected :class:`FixingRequirement` items required by the schedule."""
    if isinstance(source, FixingScheduleBinding):
        return source.requirements
    if isinstance(source, FixingSeries):
        return tuple(entry.requirement for entry in source.entries)
    raise TypeError("source must be a FixingSeries or FixingScheduleBinding")
