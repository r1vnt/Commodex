"""Instrument-independent bounded date adjustments with explicit calculation traces.

Modified rolls stay in the original month; half-month modified following stays
in the original half-month (1..15 or 16..month-end). An entirely closed permitted
period fails. End-of-month preservation belongs to calendar_days schedule policy,
which can be composed with this module. DateRange endpoints remain exclusive;
both boundary dates are adjusted as boundary dates, never as inclusive endpoints.
"""

from __future__ import annotations

import itertools
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from threading import RLock
from types import MappingProxyType

from . import business_days as bd
from . import calendar_days as cd
from .exceptions import (
    DateOutOfRangeError,
    HistoricalDataUnavailableError,
    InvalidDateRangeError,
    NoBusinessDayError,
    UnconfirmedCalendarError,
)
from .registry import CalendarRegistry
from .types import CalendarDefinition, DateRange, UTCTimestamp, YearMonth

ALGORITHMS = frozenset(
    (
        "unadjusted",
        "following",
        "modified_following",
        "preceding",
        "modified_preceding",
        "nearest",
        "half_month_modified_following",
        "strict_following",
        "strict_preceding",
        "first_business_day",
        "last_business_day",
        "calendar_month_end",
        "business_month_end",
        "custom",
    )
)


@dataclass(frozen=True, slots=True)
class AdjustmentStep:
    date: date
    eligible: bool | None
    decision: str
    calendar_id: str | None = None
    calendar_version: str | None = None


@dataclass(frozen=True, slots=True)
class AdjustmentTrace:
    original: date
    value: date
    algorithm: str
    eligibility: str
    tie_break: str
    as_of: UTCTimestamp | None
    registry_hash: str | None
    steps: tuple[AdjustmentStep, ...]
    is_projected: bool
    warnings: tuple[str, ...]
    trace_truncated: bool
    custom_id: str | None = None
    custom_version: str | None = None
    period: object = None
    parameters: Mapping = field(default_factory=lambda: MappingProxyType({}))
    max_search_days: int = 366
    trading_policy: object = None


@dataclass(frozen=True, slots=True)
class AdjustedRange:
    value: DateRange
    start_trace: AdjustmentTrace
    end_trace: AdjustmentTrace


@dataclass(frozen=True, slots=True)
class AdjustedSequence:
    value: tuple[date, ...]
    traces: tuple[AdjustmentTrace, ...]


@dataclass(frozen=True, slots=True)
class CustomAdjustment:
    name: str
    version: str
    callback: object
    require_eligible: bool = True


class AdjustmentRegistry:
    """Explicit trusted deterministic extensions, pinned by name and version.

    No imports, eval or callback loading from configuration. Determinism is a
    registration contract; Python callbacks must not depend on ambient state.
    snapshot() freezes the registrations used by a calculation.
    """

    def __init__(self):
        self._entries, self._lock, self._frozen = {}, RLock(), False

    def register(self, name, callback, *, version, require_eligible=True):
        if any(
            type(value) is not str or not value.strip() for value in (name, version)
        ):
            raise ValueError(
                "Custom adjustments require explicit nonempty identity/version pins."
            )
        if not callable(callback) or type(require_eligible) is not bool:
            raise TypeError(
                "Supply a deterministic callable and a boolean eligibility requirement."
            )
        with self._lock:
            if self._frozen or (name, version) in self._entries:
                raise ValueError(
                    "Adjustment registry is frozen or this identity/version already exists."
                )
            self._entries[name, version] = CustomAdjustment(
                name, version, callback, require_eligible
            )

    def get(self, name, version):
        with self._lock:
            if (name, version) not in self._entries:
                raise ValueError(
                    "Custom adjustment identity/version is not registered."
                )
            return self._entries[name, version]

    def snapshot(self):
        with self._lock:
            result = AdjustmentRegistry()
            result._entries, result._frozen = (
                MappingProxyType(dict(self._entries)),
                True,
            )
            return result


@dataclass(frozen=True, slots=True)
class CustomAdjustmentContext:
    original: date
    period: object
    parameters: Mapping
    as_of: UTCTimestamp | None
    max_search_days: int
    is_eligible: object


class _Context:
    def __init__(
        self,
        original,
        *,
        calendar=None,
        registry=None,
        calendar_id=None,
        version=None,
        as_of=None,
        recorded_as_of=None,
        desk=None,
        eligibility="business",
        trading_policy=None,
        max_search_days=366,
        tie_break="following",
        unknown_publication="raise",
        allow_projected=False,
    ):
        from dataclasses import replace
        from datetime import timedelta

        from .historical import HistoricalCalendar, bind_calendar
        from .versioning import CalendarVersionHistory

        self.original = bd._date(original)
        self._timedelta = timedelta
        if type(max_search_days) is not int or not 1 <= max_search_days <= 365250:
            raise ValueError("max_search_days must lie in 1..365250.")
        if eligibility not in ("business", "trading") or tie_break not in (
            "following",
            "preceding",
        ):
            raise ValueError(
                "Select business/trading eligibility and following/preceding nearest ties."
            )
        if (
            unknown_publication not in ("raise", "include_unpublished")
            or type(allow_projected) is not bool
        ):
            raise ValueError(
                "Select raise/include_unpublished and a boolean allow_projected policy."
            )
        if isinstance(calendar, str):
            if calendar_id is not None and calendar_id != calendar:
                raise ValueError("Calendar selectors conflict.")
            calendar_id, calendar = calendar, None
        if eligibility == "business" and trading_policy is not None:
            raise ValueError("Trading policy applies only to trading eligibility.")
        if eligibility == "trading":
            from .trading_days import TradingDayPolicy

            trading_policy = (
                TradingDayPolicy(allow_projected=allow_projected)
                if trading_policy is None
                else trading_policy
            )
            if not isinstance(trading_policy, TradingDayPolicy):
                raise TypeError(
                    "Expected TradingDayPolicy for trading-date adjustments."
                )
            if allow_projected and not trading_policy.allow_projected:
                trading_policy = replace(trading_policy, allow_projected=True)
        effective_allow_projected = allow_projected or bool(
            trading_policy is not None and trading_policy.allow_projected
        )
        self.eligibility, self.trading_policy = eligibility, trading_policy
        self.limit, self.tie_break = max_search_days, tie_break
        self.unknown_publication, self.allow_projected = (
            unknown_publication,
            effective_allow_projected,
        )
        self.steps, self.warnings, self.engines = [], set(), {}
        self.projected, self.truncated, self.research = False, False, False
        self._historical = None
        self._default_calendar = False
        if (
            isinstance(calendar, (HistoricalCalendar, CalendarVersionHistory))
            or registry is not None
        ):
            self._historical = bind_calendar(
                calendar,
                registry=registry,
                calendar_id=calendar_id,
                version=version,
                as_of=as_of,
                recorded_as_of=recorded_as_of,
                desk=desk,
                unknown_publication=unknown_publication,
                allow_projected=effective_allow_projected,
            )
            self.registry = self._historical.registry
            self.calendar = calendar
            self.calendar_id = self._historical.calendar_id
            self.version, self.desk = version, desk
            self.as_of = self._historical.as_of
        else:
            if recorded_as_of is not None:
                raise ValueError("recorded_as_of requires a CalendarVersionHistory.")
            if calendar_id is not None or desk is not None:
                raise ValueError(
                    "Calendar identifiers/desk selection require an explicit registry."
                )
            self.registry = None
            self._default_calendar = calendar is None and eligibility == "business"
            self.calendar = (
                bd.BusinessDayCalendar() if self._default_calendar else calendar
            )
            self.calendar_id, self.version, self.desk = calendar_id, version, desk
            self.as_of = (
                as_of
                if as_of is None or isinstance(as_of, UTCTimestamp)
                else UTCTimestamp(as_of)
            )
            pinned = getattr(self.calendar, "as_of", None)
            pinned = (
                pinned
                if pinned is None or isinstance(pinned, UTCTimestamp)
                else UTCTimestamp(pinned)
            )
            if pinned is not None and self.as_of is not None and pinned != self.as_of:
                raise ValueError(
                    "Adjustment cutoff conflicts with the supplied snapshot."
                )
            if self.as_of is None:
                self.as_of = pinned
        self.view(original)  # Validate identity and coverage even for unadjusted dates.

    def source_hash(self) -> str | None:
        if self._historical is not None:
            return self._historical._registry_or_history_hash()
        return None if self.registry is None else self.registry.registry_hash()

    def _check_projected(self, is_proj: bool) -> None:
        if not is_proj:
            return
        if not self.allow_projected:
            raise UnconfirmedCalendarError(
                "Unconfirmed calendar dates require allow_projected=True."
            )
        self.projected = True
        self.research = True
        self.warnings.add(
            "Projected or provisional calendar data explicitly authorised."
        )

    def _check_availability(self, published) -> None:
        if self.as_of is None:
            return
        stamp = (
            None
            if published is None
            else (
                published
                if isinstance(published, UTCTimestamp)
                else UTCTimestamp(published)
            )
        )
        if stamp is None:
            if self.unknown_publication == "raise":
                raise HistoricalDataUnavailableError(
                    "Publication timestamp is unknown; select an explicit information-availability policy."
                )
            self.warnings.add(
                "Unknown publication timestamp explicitly included; historical availability is unverified."
            )
            self.research = True
        elif stamp > self.as_of:
            raise HistoricalDataUnavailableError(
                "Calendar source was published after the adjustment cutoff."
            )

    def view(self, day):
        bd._date(day)
        if abs((day - self.original).days) > self.limit:
            raise NoBusinessDayError(
                "Adjustment exceeds its calendar-day search radius."
            )
        if self._historical is not None:
            view = self._historical.resolve(day)
            self.projected = self.projected or self._historical.is_projected
            self.warnings.update(self._historical.warnings)
            if self.projected or self.warnings:
                self.research = True
            return view
        view = self.calendar
        if view is None:
            raise TypeError("Trading eligibility requires a session calendar.")
        if (
            self.version is not None
            and str(getattr(view, "version", None)) != self.version
        ):
            raise ValueError(
                "Pinned adjustment version differs from the supplied calendar."
            )
        source = getattr(view, "definition", view)
        if (
            not getattr(source, "valid_from", date.min)
            <= day
            <= (getattr(source, "valid_to", None) or date.max)
        ):
            raise DateOutOfRangeError(
                "Date adjustment exceeds declared calendar coverage."
            )
        from .composite_calendars import CompositeCalendar
        from .enums import CalendarStatus
        from .holidays import HolidayCalendar, holiday_coverage
        from .sessions import SessionCalendar

        if not isinstance(source, SessionCalendar):
            status = getattr(getattr(source, "provenance", None), "status", None)
            self._check_projected(
                status in (CalendarStatus.PROJECTED, CalendarStatus.PROVISIONAL)
            )
            if isinstance(source, HolidayCalendar) and (
                self.as_of is not None or self.allow_projected
            ):
                if day == date.max:
                    raise HistoricalDataUnavailableError(
                        "Holiday coverage requires a representable exclusive date boundary."
                    )
                proof = holiday_coverage(
                    source, day, day + self._timedelta(days=1), as_of=self.as_of
                )
                if not proof.complete:
                    raise HistoricalDataUnavailableError(
                        "Historical holiday coverage is incomplete."
                    )
                self._check_projected(not proof.confirmed)
        if self.as_of is not None and not self._default_calendar:
            if not isinstance(source, (SessionCalendar, CompositeCalendar)):
                published = getattr(source, "published_at", None) or getattr(
                    getattr(source, "provenance", None), "published_at", None
                )
                self._check_availability(published)
            if isinstance(view, CalendarDefinition):
                for ov in view.overrides:
                    if ov.effective_date == day and ov.published_at is None:
                        self._check_availability(None)
                if self.unknown_publication == "raise":
                    from dataclasses import replace

                    known = tuple(
                        ov for ov in view.overrides if ov.published_at is not None
                    )
                    if len(known) != len(view.overrides):
                        view = replace(view, overrides=known)
                view = view.snapshot(self.as_of)
            elif callable(getattr(view, "_at", None)):
                view = view._at(self.as_of)
        return view

    def note(self, day, eligible, decision, view=None):
        if len(self.steps) < 4096:
            self.steps.append(
                AdjustmentStep(
                    day,
                    eligible,
                    decision,
                    getattr(view, "calendar_id", None),
                    getattr(view, "version", None),
                )
            )
        else:
            self.truncated = True

    def eligible(self, day):
        view = self.view(day)
        if self.eligibility == "business":
            result = bd.is_business_day(day, view)
        else:
            from .trading_days import _Eligibility

            key = (
                getattr(view, "calendar_id", None),
                getattr(view, "version", None),
                getattr(view, "definition_hash", None),
                id(view) if self.registry is None else None,
            )
            if key not in self.engines:
                self.engines[key] = _Eligibility(view, self.trading_policy, self.as_of)
            engine = self.engines[key]
            result = engine.qualify(day).eligible
            self.projected = self.projected or engine.is_projected
            self.warnings.update(engine._warnings)
            self.research = (
                engine.policy.allow_projected or engine.policy.missing_data != "raise"
            )
        self.note(day, result, "eligible" if result else "ineligible", view)
        return result

    def search(
        self, anchor, direction, *, include=True, lower=date.min, upper=date.max
    ):
        for offset in range(0 if include else 1, self.limit + 1):
            ordinal = anchor.toordinal() + direction * offset
            if not lower.toordinal() <= ordinal <= upper.toordinal():
                break
            candidate = date.fromordinal(ordinal)
            if self.eligible(candidate):
                return candidate
        return None


def _require(value):
    if value is None:
        raise NoBusinessDayError(
            "No eligible adjustment date exists within the permitted period/search bounds."
        )
    return value


def _calculate(
    context, algorithm, period, custom_registry, custom_id, custom_version, parameters
):
    day = context.original
    if algorithm == "unadjusted":
        context.note(day, None, "preserved_unadjusted", context.view(day))
        return day
    if algorithm == "calendar_month_end":
        result = cd.end_of_month(day)
        context.note(result, None, "calendar_month_end", context.view(result))
        return result
    if algorithm in ("first_business_day", "last_business_day", "business_month_end"):
        selected = (
            YearMonth(day.year, day.month)
            if period is None or algorithm == "business_month_end"
            else period
        )
        first, last = bd._period_bounds(selected)
        start, direction = (
            (first, 1) if algorithm == "first_business_day" else (last, -1)
        )
        return _require(context.search(start, direction, lower=first, upper=last))
    if algorithm == "custom":
        if not isinstance(custom_registry, AdjustmentRegistry):
            raise TypeError(
                "Custom adjustment requires an explicit AdjustmentRegistry."
            )
        record = custom_registry.snapshot().get(custom_id, custom_version)
        from .provenance import freeze_audit_value

        if parameters is not None and not isinstance(parameters, Mapping):
            raise TypeError("Custom adjustment parameters require a data-only mapping.")
        callback_context = CustomAdjustmentContext(
            day,
            period,
            freeze_audit_value(parameters or {}),
            context.as_of,
            context.limit,
            context.eligible,
        )
        result = bd._date(record.callback(day, callback_context))
        view = context.view(result)
        if record.require_eligible and not context.eligible(result):
            raise NoBusinessDayError("Custom adjustment returned an ineligible date.")
        context.note(result, None, f"custom:{custom_id}@{custom_version}", view)
        return result
    if algorithm in ("strict_following", "strict_preceding"):
        return _require(
            context.search(
                day, 1 if algorithm == "strict_following" else -1, include=False
            )
        )
    if context.eligible(day):
        return day
    if algorithm in ("following", "preceding"):
        return _require(
            context.search(day, 1 if algorithm == "following" else -1, include=False)
        )
    if algorithm == "nearest":
        directions = (1, -1) if context.tie_break == "following" else (-1, 1)
        for distance in range(1, context.limit + 1):
            for direction in directions:
                ordinal = day.toordinal() + direction * distance
                if date.min.toordinal() <= ordinal <= date.max.toordinal():
                    candidate = date.fromordinal(ordinal)
                    if context.eligible(candidate):
                        return candidate
        return _require(None)
    first, last = cd.start_of_month(day), cd.end_of_month(day)
    if algorithm == "half_month_modified_following":
        if day.day <= 15:
            last = day.replace(day=15)
        else:
            first = day.replace(day=16)
    direction = -1 if algorithm == "modified_preceding" else 1
    primary = context.search(day, direction, include=False, lower=first, upper=last)
    if primary is not None:
        return primary
    boundary = last if direction == 1 else first
    if abs((boundary - day).days) > context.limit:
        raise NoBusinessDayError(
            "Search limit prevents establishing the modified-roll boundary."
        )
    context.note(day, False, "permitted_boundary_reached; reversed_search")
    return _require(
        context.search(day, -direction, include=False, lower=first, upper=last)
    )


def _day_or_date(day, context):
    if "date" in context:
        if day is not None:
            raise TypeError("Supply day or date, not both.")
        return context.pop("date")
    if day is None:
        raise TypeError("adjust_* requires a day (or date=...) argument.")
    return day


def adjust_with_trace(
    day=None,
    algorithm="following",
    *,
    period=None,
    custom_registry=None,
    custom_id=None,
    custom_version=None,
    parameters=None,
    **context,
):
    day = _day_or_date(day, context)
    algorithm = getattr(algorithm, "value", algorithm)
    if algorithm not in ALGORITHMS:
        raise ValueError(
            "Unsupported adjustment algorithm; month-end preservation is a schedule policy."
        )
    if algorithm != "custom" and any(
        value is not None
        for value in (custom_registry, custom_id, custom_version, parameters)
    ):
        raise ValueError(
            "Custom registration and parameters apply only to the custom algorithm."
        )
    if period is not None and algorithm not in (
        "first_business_day",
        "last_business_day",
        "custom",
    ):
        raise ValueError(
            "An explicit period applies only to selected-period or custom adjustments."
        )
    engine = _Context(day, **context)
    value = _calculate(
        engine,
        algorithm,
        period,
        custom_registry,
        custom_id,
        custom_version,
        parameters,
    )
    engine.note(value, None, "selected", engine.view(value))
    from .provenance import freeze_audit_value

    return AdjustmentTrace(
        day,
        value,
        algorithm,
        engine.eligibility,
        engine.tie_break,
        engine.as_of,
        engine.source_hash(),
        tuple(engine.steps),
        engine.projected,
        tuple(sorted(engine.warnings)),
        engine.truncated,
        custom_id,
        custom_version,
        freeze_audit_value(period),
        freeze_audit_value(parameters or {}),
        max_search_days=engine.limit,
        trading_policy=engine.trading_policy,
    )


def adjust_date(
    day=None,
    algorithm="following",
    *,
    return_trace=False,
    return_result=False,
    **options,
):
    if type(return_trace) is not bool or type(return_result) is not bool:
        raise TypeError("return_trace and return_result must be bools.")
    day = _day_or_date(day, options)
    trace = adjust_with_trace(day, algorithm, **options)
    policy = options.get("trading_policy")
    metadata = (
        policy is not None
        and (policy.allow_projected or policy.missing_data != "raise")
        or trace.is_projected
        or bool(trace.warnings)
    )
    return trace if return_trace or return_result or metadata else trace.value


def adjust_business_date(day=None, algorithm="following", **options):
    day = _day_or_date(day, options)
    return adjust_date(day, algorithm, eligibility="business", **options)


def adjust_trading_date(day=None, algorithm="following", **options):
    day = _day_or_date(day, options)
    return adjust_date(day, algorithm, eligibility="trading", **options)


def adjust_to_period_start(day=None, period=None, **options):
    day = _day_or_date(day, options)
    return adjust_date(day, "first_business_day", period=period, **options)


def adjust_to_period_end(day=None, period=None, **options):
    day = _day_or_date(day, options)
    return adjust_date(day, "last_business_day", period=period, **options)


def adjust_date_range(
    span,
    algorithm="following",
    *,
    end_algorithm=None,
    allow_collapse=False,
    return_trace=False,
    **options,
):
    if (
        not isinstance(span, DateRange)
        or type(allow_collapse) is not bool
        or type(return_trace) is not bool
    ):
        raise TypeError("Supply a DateRange and boolean range policies.")
    options = _snapshot_options(options)
    first = adjust_with_trace(span.start, algorithm, **options)
    last = (
        first
        if span.is_empty() and end_algorithm is None
        else adjust_with_trace(
            span.end, algorithm if end_algorithm is None else end_algorithm, **options
        )
    )
    if span.is_empty() and first.value != last.value:
        raise InvalidDateRangeError(
            "Adjustment cannot turn an empty range into a nonempty interval."
        )
    if (
        first.value > last.value
        or first.value == last.value
        and not span.is_empty()
        and not allow_collapse
    ):
        raise InvalidDateRangeError(
            "Adjustment inverted or collapsed the original nonempty range."
        )
    result = AdjustedRange(DateRange(first.value, last.value), first, last)
    has_meta = (
        first.is_projected
        or last.is_projected
        or bool(first.warnings)
        or bool(last.warnings)
    )
    return result if return_trace or _research(options) or has_meta else result.value


def adjust_date_sequence(
    values,
    algorithm="following",
    *,
    collisions="preserve",
    ordering="preserve",
    return_trace=False,
    max_dates=100000,
    **options,
):
    """Retain input order; optional nondecreasing validation never sorts dates."""
    if (
        collisions not in ("preserve", "raise")
        or ordering not in ("preserve", "nondecreasing")
        or type(return_trace) is not bool
    ):
        raise ValueError("Invalid date sequence ordering/collision/trace policy.")
    if type(max_dates) is not int or not 0 <= max_dates <= 1000000:
        raise ValueError(
            "max_dates must lie in 0..1000000; use batch streaming for larger sequences."
        )
    if getattr(algorithm, "value", algorithm) not in ALGORITHMS:
        raise ValueError("Unsupported adjustment algorithm.")
    options = _snapshot_options(options)
    traces = []
    for day in values:
        if len(traces) >= max_dates:
            raise ValueError("Adjustment sequence exceeds max_dates.")
        traces.append(adjust_with_trace(day, algorithm, **options))
    traces = tuple(traces)
    result = tuple(trace.value for trace in traces)
    if collisions == "raise" and len(set(result)) != len(result):
        raise ValueError("Adjusted date sequence contains colliding dates.")
    if ordering == "nondecreasing" and any(
        a > b for a, b in itertools.pairwise(result)
    ):
        raise ValueError("Adjusted date sequence is not nondecreasing.")
    has_meta = any(trace.is_projected or trace.warnings for trace in traces)
    return (
        AdjustedSequence(result, traces)
        if return_trace or _research(options) or has_meta
        else result
    )


def _snapshot_options(options):
    options = dict(options)
    if isinstance(options.get("registry"), CalendarRegistry):
        options["registry"] = options["registry"].snapshot()
    if isinstance(options.get("custom_registry"), AdjustmentRegistry):
        options["custom_registry"] = options["custom_registry"].snapshot()
    return options


def _research(options):
    policy = options.get("trading_policy")
    return bool(options.get("allow_projected", False)) or (
        policy is not None
        and (policy.allow_projected or policy.missing_data != "raise")
    )


__all__ = [
    "ALGORITHMS",
    "AdjustedRange",
    "AdjustedSequence",
    "AdjustmentRegistry",
    "AdjustmentStep",
    "AdjustmentTrace",
    "CustomAdjustment",
    "CustomAdjustmentContext",
    "adjust_business_date",
    "adjust_date",
    "adjust_date_range",
    "adjust_date_sequence",
    "adjust_to_period_end",
    "adjust_to_period_start",
    "adjust_trading_date",
    "adjust_with_trace",
]
