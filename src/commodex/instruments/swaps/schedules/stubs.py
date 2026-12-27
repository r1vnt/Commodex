"""Short and long first or last periods.

When the swap's dates are not a whole number of periods, the odd piece is a
stub. The leg's ``stub_rule`` says where it goes and whether it stands alone
(short) or joins its neighbour (long). Confirmations often name the dates
instead: ``first_regular_start`` and ``last_regular_end`` fix where the
regular periods begin and end, and anything outside them is a stub.

A swap whose dates divide exactly has no stub, whatever the rule. With
``StubRule.NONE`` a remainder is an error, never silently absorbed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ...cashflows.schedules.frequencies import FrequencySpec, ScheduleFrequency
from ...cashflows.schedules.stubs import StubRule, generate_stub_aware_periods
from ..exceptions import InvalidSwapScheduleError

__all__ = ["Boundary", "StubRule", "regular_boundaries"]


@dataclass(frozen=True, slots=True)
class Boundary:
    """One period ``[start, end)`` before business-day adjustment."""

    start: date
    end: date  # exclusive
    is_stub: bool = False
    stub_position: str | None = None
    label: str | None = None


def _generate(start: date, end: date, frequency: FrequencySpec, rule: StubRule) -> list[Boundary]:
    try:
        periods = generate_stub_aware_periods(start, end, frequency, stub_rule=rule)
    except ValueError as exc:
        raise InvalidSwapScheduleError(str(exc)) from exc
    return [Boundary(p.start_date, p.end_date, p.is_stub, p.stub_position) for p in periods]


def regular_boundaries(start: date, end: date, frequency: FrequencySpec, rule: StubRule = StubRule.SHORT_FRONT, *,
                       first_regular_start: date | None = None,
                       last_regular_end: date | None = None) -> list[Boundary]:
    """The unadjusted periods of ``[start, end)`` (``end`` exclusive)."""
    rule = StubRule(rule)
    if first_regular_start is None and last_regular_end is None:
        return _generate(start, end, frequency, rule)
    if frequency.frequency in (ScheduleFrequency.ONCE, ScheduleFrequency.IRREGULAR):
        raise InvalidSwapScheduleError("Regular-period dates only apply to a regular frequency")
    regular_start = first_regular_start or start
    regular_end = last_regular_end or end
    if not start <= regular_start < regular_end <= end:
        raise InvalidSwapScheduleError(
            "The regular periods must lie inside the swap: start <= first_regular_start < last_regular_end <= end")
    regular = _generate(regular_start, regular_end, frequency, StubRule.NONE)
    front = [Boundary(start, regular_start, True, "front")] if start < regular_start else []
    back = [Boundary(regular_end, end, True, "back")] if regular_end < end else []
    if front and rule is StubRule.LONG_FRONT:
        first = regular.pop(0)
        front = [Boundary(start, first.end, True, "front")]
    if back and rule is StubRule.LONG_BACK:
        last = regular.pop()
        back = [Boundary(last.start, end, True, "back")]
    return [*front, *regular, *back]
