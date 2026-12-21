"""Short and long front/back stub period generation for cashflow schedules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from .frequencies import FrequencySpec, ScheduleFrequency, advance_by_frequency

__all__ = (
    "StubRule",
    "PeriodBoundary",
    "generate_stub_aware_periods",
)


class StubRule(StrEnum):
    """Stub placement convention when a schedule horizon is not an exact frequency multiple."""

    NONE = "none"
    SHORT_FRONT = "short_front"
    LONG_FRONT = "long_front"
    SHORT_BACK = "short_back"
    LONG_BACK = "long_back"


@dataclass(frozen=True, slots=True)
class PeriodBoundary:
    """Unadjusted period ``[start_date, end_date]`` with explicit stub metadata."""

    start_date: date
    end_date: date
    is_stub: bool = False
    stub_position: str | None = None

    def __post_init__(self) -> None:
        if type(self.start_date) is not date or type(self.end_date) is not date:
            raise TypeError("PeriodBoundary bounds must be datetime.date instances")
        if self.end_date <= self.start_date:
            raise ValueError(f"PeriodBoundary end_date ({self.end_date}) must be > start_date ({self.start_date})")
        if self.stub_position is not None and self.stub_position not in ("front", "back"):
            raise ValueError(f"stub_position must be 'front', 'back', or None (got {self.stub_position!r})")


def generate_stub_aware_periods(
    start_date: date,
    end_date: date,
    frequency: FrequencySpec | ScheduleFrequency,
    *,
    stub_rule: StubRule = StubRule.SHORT_FRONT,
) -> tuple[PeriodBoundary, ...]:
    """Generate consecutive unadjusted :class:`PeriodBoundary` segments honouring ``stub_rule``."""
    if type(start_date) is not date or type(end_date) is not date:
        raise TypeError("start_date and end_date must be datetime.date instances")
    if end_date <= start_date:
        raise ValueError(f"end_date ({end_date}) must be strictly after start_date ({start_date})")

    fspec = frequency if isinstance(frequency, FrequencySpec) else FrequencySpec(frequency=frequency)
    rule = stub_rule if isinstance(stub_rule, StubRule) else StubRule(str(stub_rule))

    if fspec.frequency is ScheduleFrequency.ONCE:
        return (PeriodBoundary(start_date=start_date, end_date=end_date, is_stub=False),)

    if fspec.frequency is ScheduleFrequency.IRREGULAR:
        pts = [start_date, *(d for d in fspec.explicit_dates if start_date < d < end_date), end_date]
        return tuple(PeriodBoundary(start_date=s, end_date=e, is_stub=False) for s, e in zip(pts, pts[1:]))

    if rule in (StubRule.SHORT_FRONT, StubRule.LONG_FRONT):
        # Roll backward from end_date so regular periods align to end_date
        rev_points: list[date] = [end_date]
        k = 1
        while True:
            prev = advance_by_frequency(end_date, fspec, -k)
            if prev <= start_date:
                exact_match = prev == start_date
                break
            rev_points.append(prev)
            k += 1

        rev_points.reverse()
        if exact_match:
            pts = [start_date, *rev_points]
            return tuple(PeriodBoundary(start_date=s, end_date=e, is_stub=False) for s, e in zip(pts, pts[1:]))

        if rule is StubRule.SHORT_FRONT:
            first = PeriodBoundary(start_date=start_date, end_date=rev_points[0], is_stub=True, stub_position="front")
            rest = tuple(PeriodBoundary(start_date=s, end_date=e, is_stub=False) for s, e in zip(rev_points, rev_points[1:]))
            return (first, *rest)

        # LONG_FRONT: absorb short front stub into the first regular period (when at least 2 points exist)
        if len(rev_points) >= 2:
            merged = PeriodBoundary(start_date=start_date, end_date=rev_points[1], is_stub=True, stub_position="front")
            rest = tuple(PeriodBoundary(start_date=s, end_date=e, is_stub=False) for s, e in zip(rev_points[1:], rev_points[2:]))
            return (merged, *rest)
        return (PeriodBoundary(start_date=start_date, end_date=end_date, is_stub=True, stub_position="front"),)

    # Forward roll for SHORT_BACK, LONG_BACK, and NONE
    fwd_points: list[date] = [start_date]
    k = 1
    while True:
        nxt = advance_by_frequency(start_date, fspec, k)
        if nxt >= end_date:
            exact_match = nxt == end_date
            break
        fwd_points.append(nxt)
        k += 1

    if exact_match:
        pts = [*fwd_points, end_date]
        return tuple(PeriodBoundary(start_date=s, end_date=e, is_stub=False) for s, e in zip(pts, pts[1:]))

    if rule is StubRule.NONE:
        raise ValueError(
            f"Schedule [{start_date}, {end_date}] is not an exact multiple of {fspec.frequency.value!r} "
            "and stub_rule=StubRule.NONE prohibits stub periods"
        )

    if rule is StubRule.SHORT_BACK:
        regular = tuple(PeriodBoundary(start_date=s, end_date=e, is_stub=False) for s, e in zip(fwd_points, fwd_points[1:]))
        last = PeriodBoundary(start_date=fwd_points[-1], end_date=end_date, is_stub=True, stub_position="back")
        return (*regular, last)

    # LONG_BACK: absorb short back stub into the final regular period
    if len(fwd_points) >= 2:
        regular = tuple(PeriodBoundary(start_date=s, end_date=e, is_stub=False) for s, e in zip(fwd_points[:-1], fwd_points[1:-1]))
        merged = PeriodBoundary(start_date=fwd_points[-2], end_date=end_date, is_stub=True, stub_position="back")
        return (*regular, merged)
    return (PeriodBoundary(start_date=start_date, end_date=end_date, is_stub=True, stub_position="back"),)
