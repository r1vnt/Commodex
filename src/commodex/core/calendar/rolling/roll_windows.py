"""Transfer windows are intersections of actual permitted execution intervals."""

import itertools
from dataclasses import dataclass
from datetime import date, time, timedelta

from ..lifecycle.types import instant
from ..types import IntervalSet, LocalTimestamp, TimeInterval
from .enums import RollWindowPolicy
from .exceptions import (
    InfeasibleRollError,
    InvalidRollSpecification,
    RollInformationLeakError,
)
from .types import RollExecutionSchedule


@dataclass(frozen=True, slots=True)
class RollWindow:
    trade_date: date
    intervals: IntervalSet


def generate_roll_window(
    spec,
    contracts,
    *,
    as_of,
    hard_deadline=None,
    execution_windows=None,
    calendars=None,
    timezone=None,
    trade_date_resolver=None,
):
    contracts = tuple(contracts)
    if not contracts:
        raise InvalidRollSpecification(
            "A roll window requires participating contracts."
        )
    if timezone is None and trade_date_resolver is None:
        raise InvalidRollSpecification(
            "Choose an explicit date basis or exchange trade-date resolver."
        )
    if (
        spec.window_type in ("index", "custom", "adaptive")
        and not spec.explicit_intervals
        and not spec.explicit_windows
    ):
        raise InvalidRollSpecification(
            "Index, custom and adaptive windows require an explicit versioned transfer inventory."
        )
    as_of = instant(as_of)
    deadline = None if hard_deadline is None else instant(hard_deadline)
    if (
        spec.policy == RollWindowPolicy.FIXED_END
        and deadline is None
        and spec.end_date is None
        and not spec.explicit_intervals
        and not spec.explicit_windows
    ):
        raise InvalidRollSpecification(
            "A fixed-end roll requires a declared end boundary or hard deadline."
        )
    if deadline is not None and deadline <= as_of:
        raise InfeasibleRollError("No transfer time remains before the hard deadline.")
    end = (
        min(deadline, as_of + timedelta(days=spec.max_search_days))
        if deadline is not None
        else as_of + timedelta(days=spec.max_search_days)
    )
    domain = TimeInterval(as_of, end)
    all_windows = []
    for contract in contracts:
        provided = (execution_windows or {}).get(contract.contract_id)
        if isinstance(provided, RollExecutionSchedule):
            if (
                provided.contract_id != contract.contract_id
                or provided.as_of > as_of
                or provided.recorded_as_of > as_of
            ):
                raise RollInformationLeakError(
                    "Execution schedule identity or historical cutoff conflicts with the decision."
                )
            provided = provided.intervals
        if provided is None:
            calendar = (calendars or {}).get(contract.contract_id)
            if calendar is None:
                raise InfeasibleRollError(
                    "Missing execution schedule for " + contract.contract_id
                )
            from ..sessions import session_intervals

            provided = session_intervals(calendar, as_of, end, as_of=as_of)
        if not isinstance(provided, IntervalSet) or any(
            not isinstance(i, TimeInterval) for i in provided.intervals
        ):
            raise InvalidRollSpecification(
                "Execution schedules must be absolute TimeInterval sets."
            )
        all_windows.append(provided.intersection(domain))
    common = all_windows[0]
    for windows in all_windows[1:]:
        common = common.intersection(windows)
    if spec.explicit_windows:
        windows = spec.explicit_windows
        for window in windows:
            if (
                not isinstance(window, RollWindow)
                or type(window.trade_date) is not date
            ):
                raise InvalidRollSpecification("Expected labelled RollWindow records.")
            if window.intervals.intersection(common) != window.intervals:
                raise InfeasibleRollError(
                    "Designated roll window is not jointly tradable or exceeds its deadline."
                )
        validate_roll_window(windows, as_of=as_of, hard_deadline=deadline)
        if len(windows) != spec.transfer_steps:
            raise InfeasibleRollError(
                "Designated transfer inventory does not match the declared number of steps."
            )
        return tuple(windows)
    if spec.explicit_intervals:
        if any(not isinstance(i, TimeInterval) for i in spec.explicit_intervals):
            raise InvalidRollSpecification(
                "Explicit transfers require timestamp intervals."
            )
        explicit = IntervalSet(spec.explicit_intervals)
        if explicit.intersection(common) != explicit:
            raise InfeasibleRollError(
                "Explicit roll times are not jointly tradable or exceed the deadline."
            )
        common = explicit
    grouped = {}
    for interval in common.intervals:
        pending = [interval]
        if timezone is not None:
            # Split at declared local-date boundaries; this is a range definition,
            # never a fabricated timestamp for a date-only contractual event.
            pending = []
            start = interval.start
            while start < interval.end:
                day = start.to_local(timezone).naive.date()
                if day == date.max:
                    stop = interval.end
                else:
                    stop = min(
                        interval.end,
                        LocalTimestamp.from_parts(
                            day + timedelta(days=1), time(0), timezone
                        ).to_utc(ambiguous="raise", nonexistent="raise"),
                    )
                pending.append(TimeInterval(start, stop))
                start = stop
        for piece in pending:
            day = (
                trade_date_resolver(contracts, piece.start, as_of)
                if trade_date_resolver
                else piece.start.to_local(timezone).naive.date()
            )
            if type(day) is not date:
                raise InvalidRollSpecification(
                    "Trade-date resolver must return an explicit date."
                )
            if (
                spec.start_date is not None
                and day < spec.start_date
                or spec.end_date is not None
                and day > spec.end_date
                and spec.policy != RollWindowPolicy.EXTEND
            ):
                continue
            if spec.window_type == "business_days":
                from ..business_days import is_business_day

                calendar = (calendars or {}).get("date_basis")
                if calendar is None:
                    raise InvalidRollSpecification(
                        "Business-day roll windows require their explicitly selected business calendar."
                    )
                if not is_business_day(day, calendar, as_of=as_of):
                    continue
            grouped.setdefault(day, []).append(piece)
    windows = [
        RollWindow(day, IntervalSet(intervals))
        for day, intervals in sorted(grouped.items())
    ]
    if spec.window_type == "intraday":
        if not windows:
            raise InfeasibleRollError("No common intraday window.")
        intervals = windows[0].intervals.intervals
        total = sum(
            ((i.end - i.start).days * 86400 + (i.end - i.start).seconds) * 1000000
            + (i.end - i.start).microseconds
            for i in intervals
        )
        if total < spec.transfer_steps:
            raise InfeasibleRollError(
                "Too few microseconds for distinct intraday transfer windows."
            )
        cuts = [
            total * k // spec.transfer_steps for k in range(spec.transfer_steps + 1)
        ]
        pieces = []
        for left, right in itertools.pairwise(cuts):
            offset = 0
            parts = []
            for interval in intervals:
                delta = interval.end - interval.start
                length = (
                    delta.days * 86400 + delta.seconds
                ) * 1000000 + delta.microseconds
                a, b = max(left, offset), min(right, offset + length)
                if a < b:
                    parts.append(
                        TimeInterval(
                            interval.start + timedelta(microseconds=a - offset),
                            interval.start + timedelta(microseconds=b - offset),
                        )
                    )
                offset += length
            pieces.append(RollWindow(windows[0].trade_date, IntervalSet(parts)))
        windows = pieces
    if len(windows) < spec.transfer_steps:
        if spec.policy not in (
            RollWindowPolicy.COMPRESS,
            RollWindowPolicy.REDISTRIBUTE,
        ):
            raise InfeasibleRollError(
                "Insufficient common trading dates before the deadline."
            )
        if not windows:
            raise InfeasibleRollError("No eligible transfer window.")
    if spec.policy == RollWindowPolicy.FIXED_END:
        windows = windows[-spec.transfer_steps :]
    else:
        windows = windows[: spec.transfer_steps]
    return tuple(windows)


def validate_roll_window(windows, *, as_of, hard_deadline=None):
    as_of = instant(as_of)
    previous = None
    for window in windows:
        if window.intervals.is_empty():
            raise InfeasibleRollError("Empty roll execution window.")
        for interval in window.intervals.intervals:
            if (
                not isinstance(interval, TimeInterval)
                or interval.start < as_of
                or previous is not None
                and interval.start < previous
            ):
                raise InfeasibleRollError(
                    "Invalid or nonchronological roll execution windows."
                )
            if hard_deadline is not None and interval.end > instant(hard_deadline):
                raise InfeasibleRollError("Roll window exceeds contractual deadline.")
            previous = interval.end
    return True
