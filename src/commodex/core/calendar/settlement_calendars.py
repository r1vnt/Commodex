"""Contractual settlement and payment calendars: due dates separate from fixing and delivery.

This module answers *when payment is due* under a contract:
- Fixing schedules determine which prices enter the calculation.
- Delivery calendars determine when the commodity is physically delivered.
- Settlement calendars determine when cash settlement, periodic swap payments,
  or physical invoice payments fall due on a named clearing, banking, or joint
  payment calendar.

Historical reference-data cutoffs (``as_of``, ``recorded_as_of``,
``allow_projected``, ``unknown_publication``) and business-day adjustment logic
are reused directly from ``historical``, ``business_days``, ``calendar_days``,
``adjustments``, and ``reference``.
"""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from hashlib import sha256
from typing import Any
from urllib.parse import quote

from . import business_days as bd
from . import calendar_days as cd
from .adjustments import AdjustmentTrace, adjust_with_trace
from .composite_calendars import (
    CalendarComponent,
    CalendarDateBasis,
    CompositeCalendar,
    combine_settlement_calendars,
)
from .constants import MAX_BUSINESS_DAY_SEARCH_DAYS, MAX_CALENDAR_OFFSET_DAYS
from .enums import (
    BusinessDayConvention,
    CalendarEnum,
    CalendarStatus,
    CalendarType,
    EndOfMonthPolicy,
)
from .exceptions import (
    HistoricalDataUnavailableError,
    InvalidCalendarError,
    InvalidDateError,
    InvalidOffsetError,
    MissingReferenceDataError,
    UnconfirmedCalendarError,
    UnknownCalendarError,
)
from .historical import HistoricalCalendar, bind_calendar
from .lifecycle.enums import ContractEventType
from .lifecycle.queries import event_value
from .lifecycle.types import ContractLifecycle
from .provenance import freeze_audit_value
from .reference import lookup_reference_rule
from .reference_adapters import ReferenceCalculation
from .registry import CalendarRegistry
from .timezones import from_utc
from .types import (
    CalendarDefinition,
    CalendarProvenance,
    DateRange,
    SettlementDate,
    UTCTimestamp,
    WeekMask,
    YearMonth,
)
from .versioning import CalendarVersionHistory


class SettlementAnchorKind(CalendarEnum):
    """Contractual event anchoring the start of payment-lag counting."""

    TRADE_DATE = "trade_date"
    EXPIRY = "expiry"
    FINAL_FIXING = "final_fixing"
    END_OF_DELIVERY_MONTH = "end_of_delivery_month"
    END_OF_DELIVERY_PERIOD = "end_of_delivery_period"
    LAST_ELIGIBLE_DELIVERY_DAY = "last_eligible_delivery_day"
    INVOICE_DATE = "invoice_date"
    NOTICE_DATE = "notice_date"
    EXERCISE_DATE = "exercise_date"
    EXPLICIT_DATE = "explicit_date"


class SettlementCountingBasis(CalendarEnum):
    """Counting convention linking a settlement anchor to an unadjusted or rolled due date."""

    SETTLEMENT_BUSINESS_DAYS = "settlement_business_days"
    CALENDAR_DAYS = "calendar_days"
    DAY_OF_FOLLOWING_MONTH = "day_of_following_month"
    BUSINESS_DAY_OF_FOLLOWING_MONTH = "business_day_of_following_month"
    ANCHOR_DATE = "anchor_date"


class SettlementEventType(CalendarEnum):
    """Classification of a contractual payment or settlement obligation."""

    FINAL_CASH_SETTLEMENT = "final_cash_settlement"
    PERIODIC_SWAP_PAYMENT = "periodic_swap_payment"
    PHYSICAL_INVOICE_DUE = "physical_invoice_due"
    OPTION_PREMIUM = "option_premium"
    VARIATION_MARGIN = "variation_margin"
    FEE_PAYMENT = "fee_payment"


class LatePublicationPolicy(CalendarEnum):
    """Whether delayed benchmark publication can move payment off the scheduled anchor."""

    KEEP_SCHEDULED = "keep_scheduled"
    DEFER_TO_PUBLICATION = "defer_to_publication"


SETTLEMENT_ENUMS: tuple[type[CalendarEnum], ...] = (
    SettlementAnchorKind,
    SettlementCountingBasis,
    SettlementEventType,
    LatePublicationPolicy,
)

_ALLOWED_PAYMENT_CALENDAR_TYPES = frozenset(
    {
        CalendarType.SETTLEMENT,
        CalendarType.BANKING,
        CalendarType.CLEARING,
        CalendarType.COMPOSITE,
        CalendarType.BUSINESS,
    }
)


def _require_non_empty_text(value: Any, label: str) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError(f"{label} must be a non-empty string.")
    return value.strip()


def _require_date(value: Any, label: str) -> date:
    if type(value) is not date:
        raise InvalidDateError(
            f"{label} must be an exact datetime.date, not {type(value).__name__}."
        )
    return value


def _to_instant(value: Any) -> UTCTimestamp | None:
    if value is None:
        return None
    return value if isinstance(value, UTCTimestamp) else UTCTimestamp(value)


def _date_in_tz(ts: UTCTimestamp | datetime, timezone_name: str = "UTC") -> date:
    stamp = ts if isinstance(ts, UTCTimestamp) else UTCTimestamp(ts)
    return from_utc(stamp, timezone_name).naive.date()


@dataclass(frozen=True, slots=True)
class SettlementAnchor:
    """Explicit contractual anchor preserving both scheduled and publication dates."""

    kind: SettlementAnchorKind
    scheduled_date: date
    publication_date: date | None = None
    adjusted_anchor_date: date | None = None
    reference_id: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)
    publication_timestamp: UTCTimestamp | None = None
    as_of: UTCTimestamp | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", SettlementAnchorKind.from_wire(self.kind))
        object.__setattr__(
            self,
            "scheduled_date",
            _require_date(self.scheduled_date, "SettlementAnchor.scheduled_date"),
        )
        if self.publication_timestamp is not None:
            object.__setattr__(
                self, "publication_timestamp", _to_instant(self.publication_timestamp)
            )
        if self.as_of is not None:
            object.__setattr__(self, "as_of", _to_instant(self.as_of))
        if self.publication_date is not None:
            object.__setattr__(
                self,
                "publication_date",
                _require_date(
                    self.publication_date, "SettlementAnchor.publication_date"
                ),
            )
        if self.adjusted_anchor_date is not None:
            object.__setattr__(
                self,
                "adjusted_anchor_date",
                _require_date(
                    self.adjusted_anchor_date, "SettlementAnchor.adjusted_anchor_date"
                ),
            )
        if self.reference_id is not None:
            object.__setattr__(
                self,
                "reference_id",
                _require_non_empty_text(self.reference_id, "reference_id"),
            )
        if not isinstance(self.metadata, Mapping):
            raise TypeError("SettlementAnchor.metadata must be a mapping.")
        object.__setattr__(self, "metadata", freeze_audit_value(self.metadata))


@dataclass(frozen=True, slots=True)
class SettlementLagRule:
    """Contractual counting, holiday roll, and late-publication rule for payment due dates."""

    counting_basis: SettlementCountingBasis = (
        SettlementCountingBasis.SETTLEMENT_BUSINESS_DAYS
    )
    offset: int = 0
    day_of_month: int | None = None
    month_offset: int = 1
    holiday_adjustment: BusinessDayConvention = BusinessDayConvention.FOLLOWING
    end_of_month_policy: EndOfMonthPolicy = EndOfMonthPolicy.CLAMP
    anchor_adjustment: BusinessDayConvention = BusinessDayConvention.UNADJUSTED
    late_publication_policy: LatePublicationPolicy = (
        LatePublicationPolicy.KEEP_SCHEDULED
    )
    use_adjusted_anchor: bool = True
    rule_id: str | None = None

    def __post_init__(self) -> None:
        basis = SettlementCountingBasis.from_wire(self.counting_basis)
        object.__setattr__(self, "counting_basis", basis)
        if type(self.offset) is not int:
            raise InvalidOffsetError("SettlementLagRule.offset must be an integer.")
        if abs(self.offset) > MAX_CALENDAR_OFFSET_DAYS:
            raise InvalidOffsetError(
                f"SettlementLagRule.offset exceeds maximum of {MAX_CALENDAR_OFFSET_DAYS} days."
            )
        if type(self.month_offset) is not int or abs(self.month_offset) > 1200:
            raise InvalidOffsetError(
                "SettlementLagRule.month_offset must be an integer in -1200..1200."
            )
        object.__setattr__(
            self,
            "holiday_adjustment",
            BusinessDayConvention.from_wire(self.holiday_adjustment),
        )
        eom = EndOfMonthPolicy.from_wire(self.end_of_month_policy)
        if eom == EndOfMonthPolicy.BUSINESS_MONTH_END:
            raise InvalidOffsetError(
                "Use counting_basis='business_day_of_following_month' instead of BUSINESS_MONTH_END."
            )
        object.__setattr__(self, "end_of_month_policy", eom)
        object.__setattr__(
            self,
            "anchor_adjustment",
            BusinessDayConvention.from_wire(self.anchor_adjustment),
        )
        object.__setattr__(
            self,
            "late_publication_policy",
            LatePublicationPolicy.from_wire(self.late_publication_policy),
        )
        if type(self.use_adjusted_anchor) is not bool:
            raise TypeError("use_adjusted_anchor must be a bool.")
        if self.rule_id is not None:
            object.__setattr__(
                self, "rule_id", _require_non_empty_text(self.rule_id, "rule_id")
            )

        if basis == SettlementCountingBasis.DAY_OF_FOLLOWING_MONTH:
            if type(self.day_of_month) is not int or not 1 <= self.day_of_month <= 31:
                raise InvalidOffsetError(
                    "DAY_OF_FOLLOWING_MONTH requires an integer day_of_month in 1..31."
                )
            if self.offset != 0:
                raise InvalidOffsetError(
                    "DAY_OF_FOLLOWING_MONTH uses day_of_month and month_offset, not day offset."
                )
        elif basis == SettlementCountingBasis.BUSINESS_DAY_OF_FOLLOWING_MONTH:
            if self.day_of_month is not None and (
                type(self.day_of_month) is not int or self.day_of_month == 0
            ):
                raise InvalidOffsetError(
                    "BUSINESS_DAY_OF_FOLLOWING_MONTH requires a non-zero integer index."
                )
            index = self.day_of_month if self.day_of_month is not None else self.offset
            if type(index) is not int or index == 0:
                raise InvalidOffsetError(
                    "BUSINESS_DAY_OF_FOLLOWING_MONTH requires a non-zero business-day index."
                )
        elif self.day_of_month is not None:
            raise InvalidOffsetError(
                "day_of_month applies only to *_following_month counting bases."
            )


@dataclass(frozen=True, slots=True)
class SettlementRuleSpec:
    """Complete named contract settlement rule binding event type, anchor, lag, and payment calendar."""

    spec_id: str
    event_type: SettlementEventType = SettlementEventType.FINAL_CASH_SETTLEMENT
    anchor_kind: SettlementAnchorKind = SettlementAnchorKind.FINAL_FIXING
    lag_rule: SettlementLagRule = field(default_factory=SettlementLagRule)
    payment_calendar_id: str | None = None
    trading_calendar_id: str | None = None
    description: str = ""
    version: str = "1"
    provenance: CalendarProvenance | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "spec_id", _require_non_empty_text(self.spec_id, "spec_id")
        )
        object.__setattr__(
            self, "event_type", SettlementEventType.from_wire(self.event_type)
        )
        object.__setattr__(
            self, "anchor_kind", SettlementAnchorKind.from_wire(self.anchor_kind)
        )
        if not isinstance(self.lag_rule, SettlementLagRule):
            raise TypeError("SettlementRuleSpec.lag_rule must be a SettlementLagRule.")
        if self.payment_calendar_id is not None:
            object.__setattr__(
                self,
                "payment_calendar_id",
                _require_non_empty_text(
                    self.payment_calendar_id, "payment_calendar_id"
                ),
            )
        if self.trading_calendar_id is not None:
            object.__setattr__(
                self,
                "trading_calendar_id",
                _require_non_empty_text(
                    self.trading_calendar_id, "trading_calendar_id"
                ),
            )
        object.__setattr__(
            self, "version", _require_non_empty_text(self.version, "version")
        )


@dataclass(frozen=True, slots=True)
class SettlementPaymentEvent:
    """Auditable resolved contractual payment due date."""

    event_id: str
    event_type: SettlementEventType
    payment_date: SettlementDate
    anchor_kind: SettlementAnchorKind
    scheduled_anchor_date: date
    effective_anchor_date: date
    publication_date: date | None
    shifted_by_late_publication: bool
    unadjusted_payment_date: date
    holiday_adjustment: BusinessDayConvention
    counting_basis: SettlementCountingBasis
    payment_calendar_id: str
    calendar_versions: tuple[tuple[str | None, str | None], ...] = ()
    as_of: UTCTimestamp | None = None
    is_projected: bool = False
    adjustment_trace: AdjustmentTrace | None = None
    warnings: tuple[str, ...] = ()
    anchor_reference_id: str | None = None
    spec_id: str | None = None
    provenance: CalendarProvenance | None = None
    recorded_as_of: UTCTimestamp | None = None
    publication_timestamp: UTCTimestamp | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "recorded_as_of", _to_instant(self.recorded_as_of))
        object.__setattr__(
            self, "publication_timestamp", _to_instant(self.publication_timestamp)
        )
        object.__setattr__(
            self, "event_id", _require_non_empty_text(self.event_id, "event_id")
        )
        object.__setattr__(
            self, "event_type", SettlementEventType.from_wire(self.event_type)
        )
        if not isinstance(self.payment_date, SettlementDate):
            raise TypeError("payment_date must be a SettlementDate.")
        object.__setattr__(
            self, "anchor_kind", SettlementAnchorKind.from_wire(self.anchor_kind)
        )
        _require_date(self.scheduled_anchor_date, "scheduled_anchor_date")
        _require_date(self.effective_anchor_date, "effective_anchor_date")
        if self.publication_date is not None:
            _require_date(self.publication_date, "publication_date")
        if type(self.shifted_by_late_publication) is not bool:
            raise TypeError("shifted_by_late_publication must be bool.")
        _require_date(self.unadjusted_payment_date, "unadjusted_payment_date")
        object.__setattr__(
            self,
            "holiday_adjustment",
            BusinessDayConvention.from_wire(self.holiday_adjustment),
        )
        object.__setattr__(
            self,
            "counting_basis",
            SettlementCountingBasis.from_wire(self.counting_basis),
        )
        object.__setattr__(
            self,
            "payment_calendar_id",
            _require_non_empty_text(self.payment_calendar_id, "payment_calendar_id"),
        )
        object.__setattr__(
            self, "calendar_versions", tuple((a, b) for a, b in self.calendar_versions)
        )
        if self.as_of is not None:
            object.__setattr__(self, "as_of", _to_instant(self.as_of))
        if type(self.is_projected) is not bool:
            raise TypeError("is_projected must be bool.")
        object.__setattr__(self, "warnings", tuple(self.warnings))

    @property
    def due_date(self) -> date:
        """Exact calendar date on which payment falls due."""
        return self.payment_date.value


@dataclass(frozen=True, slots=True)
class SettlementSchedule:
    """Ordered sequence of resolved contractual payment obligations."""

    schedule_id: str
    events: tuple[SettlementPaymentEvent, ...]
    payment_calendar_id: str
    contract_id: str | None = None
    spec_id: str | None = None
    as_of: UTCTimestamp | None = None
    is_projected: bool = False
    warnings: tuple[str, ...] = ()
    provenance: CalendarProvenance | None = None
    recorded_as_of: UTCTimestamp | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "recorded_as_of", _to_instant(self.recorded_as_of))
        object.__setattr__(
            self,
            "schedule_id",
            _require_non_empty_text(self.schedule_id, "schedule_id"),
        )
        events = tuple(self.events)
        if any(not isinstance(ev, SettlementPaymentEvent) for ev in events):
            raise TypeError(
                "SettlementSchedule.events must contain SettlementPaymentEvent instances."
            )
        object.__setattr__(self, "events", events)
        object.__setattr__(
            self,
            "payment_calendar_id",
            _require_non_empty_text(self.payment_calendar_id, "payment_calendar_id"),
        )
        if self.as_of is not None:
            object.__setattr__(self, "as_of", _to_instant(self.as_of))
        object.__setattr__(self, "warnings", tuple(self.warnings))

    @property
    def due_dates(self) -> tuple[date, ...]:
        """Tuple of payment due dates in schedule order."""
        return tuple(ev.due_date for ev in self.events)

    @property
    def payment_dates(self) -> tuple[SettlementDate, ...]:
        """Tuple of SettlementDate objects in schedule order."""
        return tuple(ev.payment_date for ev in self.events)

    def for_event_type(
        self, event_type: SettlementEventType | str
    ) -> tuple[SettlementPaymentEvent, ...]:
        """Return only events matching the specified contractual event type."""
        target = SettlementEventType.from_wire(event_type)
        return tuple(ev for ev in self.events if ev.event_type == target)

    def due_between(self, start: date, end: date) -> tuple[SettlementPaymentEvent, ...]:
        """Return events whose due date lies in the half-open [start, end) range."""
        span = DateRange(start, end)
        return tuple(ev for ev in self.events if ev.due_date in span)


# ---------------------------------------------------------------------------
# Payment calendar binding & historical eligibility adapter
# ---------------------------------------------------------------------------


def _validate_payment_calendar_type(cal: Any, *, allow_trading_calendar: bool) -> None:
    if allow_trading_calendar or cal is None:
        return
    source = getattr(cal, "definition", cal)
    cal_type = getattr(source, "calendar_type", None)
    if cal_type is not None:
        resolved = CalendarType.from_wire(cal_type)
        if resolved not in _ALLOWED_PAYMENT_CALENDAR_TYPES:
            raise InvalidCalendarError(
                f"Payment calendar cannot use a {resolved.value!r} calendar; supply a clearing, banking, "
                "settlement, composite, or business calendar (or set allow_trading_calendar=True)."
            )


def _component_for_joint_calendar(cal: Any, index: int) -> CalendarComponent:
    if isinstance(cal, CalendarComponent):
        return cal
    cid = (
        getattr(cal, "calendar_id", None)
        or getattr(getattr(cal, "definition", None), "calendar_id", None)
        or f"component-{index}"
    )
    ver = str(
        getattr(cal, "version", None)
        or getattr(getattr(cal, "definition", None), "version", "1")
    )
    settlement_method = (
        "is_settlement_day"
        if callable(getattr(cal, "is_settlement_day", None))
        else "is_business_day"
    )
    business_method = (
        "is_business_day"
        if callable(getattr(cal, "is_business_day", None))
        else settlement_method
    )
    return CalendarComponent(
        str(cid),
        ver,
        cal,
        business_method=business_method,
        settlement_method=settlement_method,
    )


class _PaymentCalendarAdapter:
    """Adapter unifying direct, composite, and historical calendars onto ``is_business_day``."""

    def __init__(
        self,
        calendar: Any,
        *,
        historical: HistoricalCalendar | None = None,
        calendar_id: str = "SETTLEMENT.DEFAULT",
        as_of: UTCTimestamp | None = None,
        allow_projected: bool = False,
        allow_trading_calendar: bool = False,
        warnings: list[str] | None = None,
    ) -> None:
        self._calendar = calendar
        self._historical = historical
        self.calendar_id = calendar_id
        self._warnings: list[str] = list(warnings or ())
        self._as_of = as_of
        self._allow_projected = allow_projected
        self._allow_trading_calendar = allow_trading_calendar
        source = getattr(calendar, "definition", calendar)
        self.version = getattr(source, "version", getattr(calendar, "version", None))
        self.valid_from = getattr(
            historical, "valid_from", getattr(source, "valid_from", date.min)
        )
        upper = getattr(historical, "valid_to", getattr(source, "valid_to", None))
        self.valid_to = date.max if upper is None else upper
        self.provenance = getattr(
            source, "provenance", getattr(calendar, "provenance", None)
        )
        self.published_at = getattr(
            source, "published_at", getattr(calendar, "published_at", None)
        )
        self.definition = source if isinstance(source, CalendarDefinition) else self

    def _historical_validate(self, day: date) -> None:
        if self._historical is not None:
            view = self._historical.resolve(day)
            _validate_payment_calendar_type(
                view, allow_trading_calendar=self._allow_trading_calendar
            )

    def _at(self, cutoff: UTCTimestamp | None) -> _PaymentCalendarAdapter:
        if cutoff is None or self._historical is not None:
            return self
        if callable(getattr(self._calendar, "_at", None)):
            updated = self._calendar._at(cutoff)
            return _PaymentCalendarAdapter(
                updated,
                calendar_id=self.calendar_id,
                as_of=cutoff,
                allow_projected=self._allow_projected,
                allow_trading_calendar=self._allow_trading_calendar,
                warnings=self._warnings,
            )
        return self

    def weekmask_for_date(self, day: date) -> WeekMask:
        target = self._historical if self._historical is not None else self._calendar
        method = getattr(target, "weekmask_for_date", None)
        if callable(method):
            return WeekMask.from_spec(method(day))
        source = getattr(target, "definition", target)
        mask = getattr(source, "weekmask", None)
        return WeekMask.MON_FRI if mask is None else WeekMask.from_spec(mask)

    def is_business_day(self, day: date) -> bool:
        if self._historical is not None:
            view = self._historical.resolve(day)
            _validate_payment_calendar_type(
                view, allow_trading_calendar=self._allow_trading_calendar
            )
            if callable(getattr(view, "is_settlement_day", None)):
                return bool(view.is_settlement_day(day))
            return bool(view.is_business_day(day))
        if isinstance(self._calendar, CompositeCalendar):
            return bool(self._calendar.is_settlement_day(day, as_of=self._as_of))
        if callable(getattr(self._calendar, "is_settlement_day", None)):
            return bool(self._calendar.is_settlement_day(day))
        return bool(self._calendar.is_business_day(day))

    def is_holiday(self, day: date) -> bool:
        if self._historical is not None:
            return bool(self._historical.is_holiday(day))
        if callable(getattr(self._calendar, "is_holiday", None)):
            return bool(self._calendar.is_holiday(day))
        return not self.is_business_day(day)


def _bind_payment_calendar(
    payment_calendar: Any = None,
    *,
    registry: CalendarRegistry | None = None,
    calendar_id: str | None = None,
    version: str | None = None,
    as_of: UTCTimestamp | datetime | None = None,
    recorded_as_of: UTCTimestamp | datetime | None = None,
    unknown_publication: str = "raise",
    allow_projected: bool = False,
    allow_trading_calendar: bool = False,
) -> tuple[_PaymentCalendarAdapter, bool, UTCTimestamp | None]:
    """Resolve a direct, composite, sequence, or registry-backed payment calendar."""
    actual_id = getattr(payment_calendar, "calendar_id", None) or getattr(
        getattr(payment_calendar, "definition", None), "calendar_id", None
    )
    if calendar_id is not None and actual_id is not None and calendar_id != actual_id:
        raise InvalidCalendarError(
            f"Payment calendar identity {actual_id!r} conflicts with rule calendar {calendar_id!r}."
        )
    cutoff = _to_instant(as_of)
    rec_cutoff = _to_instant(recorded_as_of)
    warnings: list[str] = []

    if isinstance(payment_calendar, Sequence) and not isinstance(
        payment_calendar, (str, bytes)
    ):
        if not payment_calendar:
            raise InvalidCalendarError(
                "Joint payment calendar sequence cannot be empty."
            )
        components = tuple(
            _component_for_joint_calendar(part, idx)
            for idx, part in enumerate(payment_calendar)
        )
        joint_id = calendar_id or "+".join(comp.calendar_id for comp in components)
        payment_calendar = combine_settlement_calendars(
            joint_id, components, date_basis=CalendarDateBasis("UTC")
        )

    if isinstance(payment_calendar, str):
        if calendar_id is not None and calendar_id != payment_calendar:
            raise InvalidCalendarError(
                f"Conflicting payment calendar identifiers: {payment_calendar!r} vs {calendar_id!r}."
            )
        calendar_id = payment_calendar
        payment_calendar = None

    if (
        isinstance(payment_calendar, (HistoricalCalendar, CalendarVersionHistory))
        or registry is not None
        or (isinstance(payment_calendar, CalendarDefinition) and cutoff is not None)
    ):
        if payment_calendar is None and registry is not None and calendar_id is None:
            raise UnknownCalendarError(
                "Registry lookup requires payment_calendar or calendar_id."
            )
        if (
            payment_calendar is None
            and registry is not None
            and calendar_id is not None
        ):
            try:
                bound = bind_calendar(
                    registry=registry,
                    calendar_id=calendar_id,
                    version=version,
                    as_of=cutoff,
                    recorded_as_of=rec_cutoff,
                    unknown_publication=unknown_publication,
                    allow_projected=allow_projected,
                )
            except KeyError as exc:
                raise UnknownCalendarError(
                    f"Unknown payment calendar {calendar_id!r}.",
                    calendar_id=calendar_id,
                    cause=exc,
                ) from exc
        else:
            bound = bind_calendar(
                payment_calendar,
                registry=registry,
                calendar_id=calendar_id,
                version=version,
                as_of=cutoff,
                recorded_as_of=rec_cutoff,
                unknown_publication=unknown_publication,
                allow_projected=allow_projected,
            )
        resolved_id = bound.calendar_id or calendar_id or "SETTLEMENT.HISTORICAL"
        adapter = _PaymentCalendarAdapter(
            bound,
            historical=bound,
            calendar_id=resolved_id,
            as_of=bound.as_of,
            allow_projected=allow_projected,
            allow_trading_calendar=allow_trading_calendar,
            warnings=warnings,
        )
        return adapter, True, bound.as_of

    if rec_cutoff is not None:
        raise ValueError(
            "recorded_as_of requires a CalendarVersionHistory or registry-backed historical calendar."
        )

    if payment_calendar is None:
        if calendar_id is not None:
            raise UnknownCalendarError(
                f"Named payment calendar {calendar_id!r} requires a CalendarRegistry or explicit calendar object.",
                calendar_id=calendar_id,
            )
        default_cal = bd.BusinessDayCalendar()
        return (
            _PaymentCalendarAdapter(
                default_cal,
                calendar_id="SETTLEMENT.DEFAULT",
                as_of=cutoff,
                allow_projected=allow_projected,
                allow_trading_calendar=allow_trading_calendar,
                warnings=warnings,
            ),
            False,
            cutoff,
        )

    _validate_payment_calendar_type(
        payment_calendar, allow_trading_calendar=allow_trading_calendar
    )
    if cutoff is not None and callable(getattr(payment_calendar, "_at", None)):
        # Ensure CompositeCalendar / Calendar enforces as_of across components/overrides up front
        payment_calendar = payment_calendar._at(cutoff)
    resolved_id = (
        calendar_id
        or getattr(payment_calendar, "calendar_id", None)
        or getattr(getattr(payment_calendar, "definition", None), "calendar_id", None)
        or "SETTLEMENT.CUSTOM"
    )
    return (
        _PaymentCalendarAdapter(
            payment_calendar,
            calendar_id=str(resolved_id),
            as_of=cutoff,
            allow_projected=allow_projected,
            allow_trading_calendar=allow_trading_calendar,
            warnings=warnings,
        ),
        False,
        cutoff,
    )


# ---------------------------------------------------------------------------
# Explicit settlement anchor resolution & late-publication policy
# ---------------------------------------------------------------------------


_LIFECYCLE_EVENT_BY_ANCHOR_KIND: dict[SettlementAnchorKind, str] = {
    SettlementAnchorKind.TRADE_DATE: ContractEventType.FTD.value,
    SettlementAnchorKind.EXPIRY: ContractEventType.EXP.value,
    SettlementAnchorKind.FINAL_FIXING: ContractEventType.FIX_END.value,
    SettlementAnchorKind.END_OF_DELIVERY_MONTH: ContractEventType.LDD.value,
    SettlementAnchorKind.END_OF_DELIVERY_PERIOD: ContractEventType.LDD.value,
    SettlementAnchorKind.NOTICE_DATE: ContractEventType.FND.value,
    SettlementAnchorKind.EXERCISE_DATE: ContractEventType.EXP.value,
}


def _extract_fixing_entry(
    entry: Any, timezone_name: str = "UTC"
) -> tuple[date, date | None, UTCTimestamp | None, str]:
    """Preserve actual publication instant until settlement validates its information cutoff."""
    fixing = getattr(entry, "fixing", entry)
    obs = getattr(entry, "observation", None)
    sched = getattr(fixing, "scheduled_date", None) or _date_in_tz(
        fixing.observation_timestamp, timezone_name
    )
    return (
        sched,
        getattr(fixing, "adjusted_date", None),
        getattr(obs, "published_at", None),
        fixing.fixing_id,
    )


def _final_scheduled_fixing(entries: Any) -> Any:
    """Final means greatest (scheduled date, observation timestamp, fixing ID), independent of rolls/publication."""
    return max(
        entries,
        key=lambda e: (
            _extract_fixing_entry(e)[0],
            getattr(e, "fixing", e).observation_timestamp,
            _extract_fixing_entry(e)[3],
        ),
    )


def _validate_anchor_cutoff(
    anchor: Any,
    cutoff: UTCTimestamp | None,
    recorded_cutoff: UTCTimestamp | None = None,
) -> None:
    observation = getattr(anchor, "observation", None)
    recorded = getattr(observation, "recorded_at", None)
    if (
        recorded_cutoff is not None
        and recorded is not None
        and _to_instant(recorded) > recorded_cutoff
    ):
        raise HistoricalDataUnavailableError(
            "Fixing observation was recorded after the settlement replay cutoff."
        )
    source_cutoff = getattr(anchor, "as_of", None)
    if (
        cutoff is not None
        and source_cutoff is not None
        and _to_instant(source_cutoff) > cutoff
    ):
        raise HistoricalDataUnavailableError(
            "Settlement anchor was resolved after the requested information cutoff."
        )
    publication = getattr(anchor, "publication_timestamp", None)
    observation = getattr(anchor, "observation", None)
    publication = publication or getattr(observation, "published_at", None)
    if (
        cutoff is not None
        and publication is not None
        and _to_instant(publication) > cutoff
    ):
        raise HistoricalDataUnavailableError(
            "Fixing publication is after the settlement information cutoff."
        )
    for attribute in ("results", "entries"):
        for entry in getattr(anchor, attribute, ()):
            _validate_anchor_cutoff(entry, cutoff, recorded_cutoff)


def resolve_settlement_anchor(
    anchor: Any,
    *,
    kind: SettlementAnchorKind | str | None = None,
    timezone_name: str | None = None,
) -> SettlementAnchor:
    """Normalise a date or calendar domain object into an explicit :class:`SettlementAnchor`.

    Final fixing means the maximum (scheduled date, observation timestamp, fixing ID);
    adjusted dates and actual publication order do not change the scheduled final fixing.

    Supported inputs:
    - :class:`SettlementAnchor` (conflicting explicit kinds are rejected)
    - ``datetime.date`` (paired with *kind*, defaulting to ``EXPLICIT_DATE``)
    - ``ScheduledFixing``, ``ResolvedFixing``, ``PartialFixingEntry``, ``FixingSchedule``, ``FixingScheduleResult``, ``PartialFixingSummary``
    - ``YearMonth`` (resolves to the last day of month with ``END_OF_DELIVERY_MONTH``)
    - ``DateRange``, ``PricingPeriod``, ``DeliverySchedule`` (resolves inclusive end date cleanly)
    - ``ContractLifecycle`` (resolves the lifecycle event matching *kind*)
    """
    explicit_kind = SettlementAnchorKind.from_wire(kind) if kind is not None else None

    if isinstance(anchor, SettlementAnchor):
        if explicit_kind is not None and explicit_kind != anchor.kind:
            raise ValueError(
                f"Anchor kind conflict: {anchor.kind.value!r} vs {explicit_kind.value!r}."
            )
        if anchor.publication_timestamp is not None and timezone_name is not None:
            from dataclasses import replace

            return replace(
                anchor,
                publication_date=_date_in_tz(
                    anchor.publication_timestamp, timezone_name
                ),
            )
        return anchor

    if type(anchor) is date:
        return SettlementAnchor(
            kind=explicit_kind or SettlementAnchorKind.EXPLICIT_DATE,
            scheduled_date=anchor,
        )

    if isinstance(anchor, YearMonth):
        last = (
            anchor.to_date_range().end - cd._timedelta_one()
            if hasattr(cd, "_timedelta_one")
            else date(
                anchor.year, anchor.month, monthrange(anchor.year, anchor.month)[1]
            )
        )
        return SettlementAnchor(
            kind=explicit_kind or SettlementAnchorKind.END_OF_DELIVERY_MONTH,
            scheduled_date=last,
            reference_id=f"{anchor.year:04d}-{anchor.month:02d}",
        )

    if isinstance(anchor, DateRange):
        inclusive_end = cd.subtract_days(anchor.end, 1)
        return SettlementAnchor(
            kind=explicit_kind or SettlementAnchorKind.END_OF_DELIVERY_PERIOD,
            scheduled_date=(
                date(
                    inclusive_end.year,
                    inclusive_end.month,
                    monthrange(inclusive_end.year, inclusive_end.month)[1],
                )
                if explicit_kind == SettlementAnchorKind.END_OF_DELIVERY_MONTH
                else inclusive_end
            ),
        )

    # ScheduledFixing / ResolvedFixing / PartialFixingEntry
    if hasattr(anchor, "fixing_id") or (
        hasattr(anchor, "fixing") and hasattr(anchor, "status")
    ):
        sched, adj, pub, ref_id = _extract_fixing_entry(anchor, timezone_name or "UTC")
        return SettlementAnchor(
            kind=explicit_kind or SettlementAnchorKind.FINAL_FIXING,
            scheduled_date=sched,
            adjusted_anchor_date=adj,
            publication_date=_date_in_tz(pub, timezone_name or "UTC")
            if pub is not None
            else None,
            publication_timestamp=pub,
            as_of=getattr(anchor, "as_of", None),
            reference_id=ref_id,
        )

    # FixingScheduleResult / PartialFixingSummary
    if hasattr(anchor, "results") and hasattr(anchor, "schedule"):
        results = anchor.results
        if not results:
            raise MissingReferenceDataError(
                "Cannot anchor payment to an empty fixing schedule."
            )
        last = _final_scheduled_fixing(results)
        sched, adj, pub, ref_id = _extract_fixing_entry(last, timezone_name or "UTC")
        return SettlementAnchor(
            kind=explicit_kind or SettlementAnchorKind.FINAL_FIXING,
            scheduled_date=sched,
            adjusted_anchor_date=adj,
            publication_date=_date_in_tz(pub, timezone_name or "UTC")
            if pub is not None
            else None,
            publication_timestamp=pub,
            as_of=getattr(anchor, "as_of", None),
            reference_id=f"{anchor.schedule.schedule_id}:{ref_id}",
        )

    if hasattr(anchor, "entries") and hasattr(anchor, "schedule_id"):
        entries = anchor.entries
        if not entries:
            raise MissingReferenceDataError(
                "Cannot anchor payment to an empty partial fixing summary."
            )
        last = _final_scheduled_fixing(entries)
        sched, adj, pub, ref_id = _extract_fixing_entry(last, timezone_name or "UTC")
        return SettlementAnchor(
            kind=explicit_kind or SettlementAnchorKind.FINAL_FIXING,
            scheduled_date=sched,
            adjusted_anchor_date=adj,
            publication_date=_date_in_tz(pub, timezone_name or "UTC")
            if pub is not None
            else None,
            publication_timestamp=pub,
            as_of=getattr(anchor, "as_of", None),
            reference_id=f"{anchor.schedule_id}:{ref_id}",
        )

    # FixingSchedule
    if hasattr(anchor, "fixings") and hasattr(anchor, "schedule_id"):
        fixings = anchor.fixings
        if not fixings:
            raise MissingReferenceDataError(
                "Cannot anchor payment to an empty fixing schedule."
            )
        sched, adj, pub, ref_id = _extract_fixing_entry(
            _final_scheduled_fixing(fixings), timezone_name or "UTC"
        )
        return SettlementAnchor(
            kind=explicit_kind or SettlementAnchorKind.FINAL_FIXING,
            scheduled_date=sched,
            adjusted_anchor_date=adj,
            publication_date=_date_in_tz(pub, timezone_name or "UTC")
            if pub is not None
            else None,
            publication_timestamp=pub,
            as_of=getattr(anchor, "as_of", None),
            reference_id=f"{anchor.schedule_id}:{ref_id}",
        )

    # Both delivery schedule families adapt through their contractual PricingPeriod.
    if hasattr(anchor, "intervals") and (
        hasattr(anchor, "period_id") or hasattr(anchor, "period")
    ):
        period = getattr(anchor, "period", None)
        target = explicit_kind or SettlementAnchorKind.END_OF_DELIVERY_PERIOD
        if target != SettlementAnchorKind.LAST_ELIGIBLE_DELIVERY_DAY:
            if period is None:
                raise MissingReferenceDataError(
                    "Delivery schedule requires its contractual period for this anchor; use LAST_ELIGIBLE_DELIVERY_DAY for eligible delivery."
                )
            return resolve_settlement_anchor(
                period, kind=target, timezone_name=timezone_name
            )
        if not anchor.intervals:
            raise MissingReferenceDataError(
                "DeliverySchedule has no delivery intervals to anchor payment."
            )
        last = anchor.intervals[-1]
        if hasattr(last, "delivery_date"):
            last_day = last.delivery_date
        else:
            from datetime import timedelta

            tz = timezone_name or getattr(anchor, "timezone", "UTC")
            last_day = _date_in_tz(last.end - timedelta(microseconds=1), tz)
        return SettlementAnchor(
            target,
            last_day,
            reference_id=getattr(anchor, "period_id", None) or period.period_id,
        )

    # PricingPeriod retains contractual boundaries independently of its eligible mask.
    if (
        hasattr(anchor, "start")
        and hasattr(anchor, "end")
        and hasattr(anchor, "profile")
    ):
        from datetime import timedelta

        from .periods.profiles import operational_day

        target = explicit_kind or SettlementAnchorKind.END_OF_DELIVERY_PERIOD
        if target == SettlementAnchorKind.LAST_ELIGIBLE_DELIVERY_DAY:
            intervals = tuple(anchor.eligible_intervals)
            if not intervals:
                raise MissingReferenceDataError(
                    "Period has no eligible delivery intervals."
                )
            end = intervals[-1].end
        else:
            end = anchor.end
        inclusive_end = operational_day(end - timedelta(microseconds=1), anchor.profile)
        if target == SettlementAnchorKind.END_OF_DELIVERY_MONTH:
            inclusive_end = date(
                inclusive_end.year,
                inclusive_end.month,
                monthrange(inclusive_end.year, inclusive_end.month)[1],
            )
        return SettlementAnchor(
            target,
            inclusive_end,
            reference_id=getattr(anchor, "period_id", None),
            as_of=getattr(anchor, "as_of", None),
        )

    # ContractLifecycle
    if isinstance(anchor, ContractLifecycle):
        target_kind = explicit_kind or SettlementAnchorKind.EXPIRY
        event_code = _LIFECYCLE_EVENT_BY_ANCHOR_KIND.get(target_kind)
        if event_code is None:
            raise InvalidDateError(
                f"No standard lifecycle event maps to anchor kind {target_kind.value!r}."
            )
        val = event_value(anchor, event_code, precision="date")
        resolved_date = (
            val.value if hasattr(val, "value") and type(val.value) is date else val
        )
        return SettlementAnchor(
            kind=target_kind,
            scheduled_date=_require_date(resolved_date, f"lifecycle.{event_code}"),
            reference_id=anchor.contract.contract_id,
        )

    raise TypeError(f"Unsupported settlement anchor type: {type(anchor).__name__}.")


def _evaluate_anchor_date(
    anchor: SettlementAnchor,
    lag_rule: SettlementLagRule,
) -> tuple[date, date, bool, list[str]]:
    """Apply explicit late-publication policy while keeping the anchor explicit."""
    warnings: list[str] = []
    base_date = (
        anchor.adjusted_anchor_date
        if lag_rule.use_adjusted_anchor and anchor.adjusted_anchor_date is not None
        else anchor.scheduled_date
    )
    shifted = False
    if lag_rule.late_publication_policy == LatePublicationPolicy.KEEP_SCHEDULED:
        if anchor.publication_date is not None and anchor.publication_date > base_date:
            warnings.append(
                f"Late publication on {anchor.publication_date.isoformat()} did not move payment anchor "
                f"{base_date.isoformat()} under KEEP_SCHEDULED."
            )
        return base_date, base_date, False, warnings

    # DEFER_TO_PUBLICATION
    if anchor.publication_date is None:
        raise HistoricalDataUnavailableError(
            "Contract specifies deferring payment on late publication, but actual publication_date is not available.",
            calculation_rule=lag_rule.rule_id,
            requested_date=base_date,
        )
    if anchor.publication_date > base_date:
        shifted = True
        return base_date, anchor.publication_date, shifted, warnings
    return base_date, base_date, False, warnings


# ---------------------------------------------------------------------------
# Payment date calculation & schedule generation
# ---------------------------------------------------------------------------


def _build_lag_rule(
    lag_rule: SettlementLagRule | None = None,
    *,
    counting_basis: SettlementCountingBasis | str | None = None,
    offset: int | None = None,
    day_of_month: int | None = None,
    month_offset: int | None = None,
    holiday_adjustment: BusinessDayConvention | str | None = None,
    end_of_month_policy: EndOfMonthPolicy | str | None = None,
    anchor_adjustment: BusinessDayConvention | str | None = None,
    late_publication_policy: LatePublicationPolicy | str | None = None,
    use_adjusted_anchor: bool | None = None,
) -> SettlementLagRule:
    if lag_rule is not None:
        if any(
            v is not None
            for v in (
                counting_basis,
                offset,
                day_of_month,
                month_offset,
                holiday_adjustment,
                end_of_month_policy,
                anchor_adjustment,
                late_publication_policy,
                use_adjusted_anchor,
            )
        ):
            raise ValueError(
                "Pass either a SettlementLagRule or individual lag parameters, not both."
            )
        if not isinstance(lag_rule, SettlementLagRule):
            raise TypeError("lag_rule must be a SettlementLagRule.")
        return lag_rule

    basis = (
        SettlementCountingBasis.from_wire(counting_basis)
        if counting_basis is not None
        else (
            SettlementCountingBasis.DAY_OF_FOLLOWING_MONTH
            if day_of_month is not None
            else SettlementCountingBasis.SETTLEMENT_BUSINESS_DAYS
        )
    )
    return SettlementLagRule(
        counting_basis=basis,
        offset=0 if offset is None else offset,
        day_of_month=day_of_month,
        month_offset=1 if month_offset is None else month_offset,
        holiday_adjustment=(
            BusinessDayConvention.FOLLOWING
            if holiday_adjustment is None
            else BusinessDayConvention.from_wire(holiday_adjustment)
        ),
        end_of_month_policy=(
            EndOfMonthPolicy.CLAMP
            if end_of_month_policy is None
            else EndOfMonthPolicy.from_wire(end_of_month_policy)
        ),
        anchor_adjustment=(
            BusinessDayConvention.UNADJUSTED
            if anchor_adjustment is None
            else BusinessDayConvention.from_wire(anchor_adjustment)
        ),
        late_publication_policy=(
            LatePublicationPolicy.KEEP_SCHEDULED
            if late_publication_policy is None
            else LatePublicationPolicy.from_wire(late_publication_policy)
        ),
        use_adjusted_anchor=True
        if use_adjusted_anchor is None
        else use_adjusted_anchor,
    )


def _compute_day_of_following_month(anchor: date, lag_rule: SettlementLagRule) -> date:
    month_anchor = date(anchor.year, anchor.month, 1)
    target_ym_first = cd.add_months(month_anchor, lag_rule.month_offset)
    last_dom = monthrange(target_ym_first.year, target_ym_first.month)[1]
    assert lag_rule.day_of_month is not None
    if lag_rule.day_of_month > last_dom:
        if lag_rule.end_of_month_policy == EndOfMonthPolicy.REJECT:
            raise InvalidOffsetError(
                f"Target month {target_ym_first.year:04d}-{target_ym_first.month:02d} does not contain day {lag_rule.day_of_month}."
            )
        target_day = last_dom
    else:
        target_day = lag_rule.day_of_month
    return date(target_ym_first.year, target_ym_first.month, target_day)


def resolve_payment_date(
    anchor: Any,
    *,
    lag_rule: SettlementLagRule | None = None,
    spec: SettlementRuleSpec | None = None,
    counting_basis: SettlementCountingBasis | str | None = None,
    offset: int | None = None,
    day_of_month: int | None = None,
    month_offset: int | None = None,
    holiday_adjustment: BusinessDayConvention | str | None = None,
    end_of_month_policy: EndOfMonthPolicy | str | None = None,
    anchor_adjustment: BusinessDayConvention | str | None = None,
    late_publication_policy: LatePublicationPolicy | str | None = None,
    use_adjusted_anchor: bool | None = None,
    anchor_kind: SettlementAnchorKind | str | None = None,
    event_type: SettlementEventType | str = SettlementEventType.FINAL_CASH_SETTLEMENT,
    event_id: str | None = None,
    spec_id: str | None = None,
    payment_calendar: Any = None,
    registry: CalendarRegistry | None = None,
    calendar_id: str | None = None,
    version: str | None = None,
    as_of: UTCTimestamp | datetime | None = None,
    recorded_as_of: UTCTimestamp | datetime | None = None,
    unknown_publication: str = "raise",
    allow_projected: bool = False,
    allow_trading_calendar: bool = False,
    max_search_days: int = MAX_BUSINESS_DAY_SEARCH_DAYS,
    timezone_name: str | None = None,
    provenance: CalendarProvenance | None = None,
) -> SettlementPaymentEvent:
    """Resolve when a contractual payment falls due under a payment calendar and lag rule."""
    if spec is not None:
        if lag_rule is not None or (
            anchor_kind is not None
            and SettlementAnchorKind.from_wire(anchor_kind) != spec.anchor_kind
        ):
            raise ValueError("Settlement terms conflict with the named rule.")
        lag_rule, anchor_kind, event_type = (
            spec.lag_rule,
            spec.anchor_kind,
            spec.event_type,
        )
        if (
            spec.payment_calendar_id is not None
            and calendar_id is not None
            and spec.payment_calendar_id != calendar_id
        ):
            raise InvalidCalendarError(
                "Payment calendar identifier conflicts with the named settlement rule."
            )
        calendar_id = spec.payment_calendar_id or calendar_id
        spec_id = spec.spec_id
    rule = _build_lag_rule(
        lag_rule,
        counting_basis=counting_basis,
        offset=offset,
        day_of_month=day_of_month,
        month_offset=month_offset,
        holiday_adjustment=holiday_adjustment,
        end_of_month_policy=end_of_month_policy,
        anchor_adjustment=anchor_adjustment,
        late_publication_policy=late_publication_policy,
        use_adjusted_anchor=use_adjusted_anchor,
    )
    as_of = as_of if as_of is not None else getattr(anchor, "as_of", None)
    _validate_anchor_cutoff(anchor, _to_instant(as_of), _to_instant(recorded_as_of))
    resolved_anchor = resolve_settlement_anchor(
        anchor, kind=anchor_kind, timezone_name=timezone_name
    )
    _validate_anchor_cutoff(resolved_anchor, _to_instant(as_of))
    scheduled_anchor_date, effective_anchor_date, shifted_by_pub, anchor_warnings = (
        _evaluate_anchor_date(
            resolved_anchor,
            rule,
        )
    )
    adapter, is_bound_historical, cutoff = _bind_payment_calendar(
        payment_calendar,
        registry=registry,
        calendar_id=calendar_id,
        version=version,
        as_of=as_of,
        recorded_as_of=recorded_as_of,
        unknown_publication=unknown_publication,
        allow_projected=allow_projected,
        allow_trading_calendar=allow_trading_calendar,
    )

    # Adjust options passed directly to adjustments.adjust_with_trace; historical validation
    # is already delegated inside adapter._historical_validate so registry=None avoids double-binding.
    adj_options: dict[str, Any] = {
        "calendar": adapter,
        "max_search_days": max_search_days,
        "unknown_publication": unknown_publication,
        "allow_projected": allow_projected,
    }
    if not is_bound_historical and cutoff is not None:
        adj_options["as_of"] = cutoff

    anchor_for_count = effective_anchor_date
    if rule.anchor_adjustment != BusinessDayConvention.UNADJUSTED:
        anchor_trace = adjust_with_trace(
            anchor_for_count, rule.anchor_adjustment, **adj_options
        )
        anchor_for_count = anchor_trace.value

    if rule.counting_basis == SettlementCountingBasis.SETTLEMENT_BUSINESS_DAYS:
        if rule.offset == 0:
            unadjusted_due = anchor_for_count
            trace = adjust_with_trace(
                unadjusted_due, rule.holiday_adjustment, **adj_options
            )
            due = trace.value
        else:
            unadjusted_due = bd.add_business_days(
                anchor_for_count,
                rule.offset,
                calendar=adapter,
                max_search_days=max_search_days,
            )
            trace = adjust_with_trace(
                unadjusted_due, rule.holiday_adjustment, **adj_options
            )
            due = trace.value
    elif rule.counting_basis == SettlementCountingBasis.CALENDAR_DAYS:
        unadjusted_due = cd.add_days(anchor_for_count, rule.offset)
        trace = adjust_with_trace(
            unadjusted_due, rule.holiday_adjustment, **adj_options
        )
        due = trace.value
    elif rule.counting_basis == SettlementCountingBasis.DAY_OF_FOLLOWING_MONTH:
        unadjusted_due = _compute_day_of_following_month(anchor_for_count, rule)
        trace = adjust_with_trace(
            unadjusted_due, rule.holiday_adjustment, **adj_options
        )
        due = trace.value
    elif rule.counting_basis == SettlementCountingBasis.BUSINESS_DAY_OF_FOLLOWING_MONTH:
        month_anchor = date(anchor_for_count.year, anchor_for_count.month, 1)
        target_first = cd.add_months(month_anchor, rule.month_offset)
        target_ym = YearMonth(target_first.year, target_first.month)
        index = rule.day_of_month if rule.day_of_month is not None else rule.offset
        due = (
            bd.last_business_day(target_ym, calendar=adapter)
            if index == -1
            else bd.nth_business_day(target_ym, index, calendar=adapter)
        )
        unadjusted_due = due
        trace = adjust_with_trace(
            unadjusted_due, rule.holiday_adjustment, **adj_options
        )
        due = trace.value
    else:  # ANCHOR_DATE
        unadjusted_due = anchor_for_count
        trace = adjust_with_trace(
            unadjusted_due, rule.holiday_adjustment, **adj_options
        )
        due = trace.value

    versions: tuple[tuple[str | None, str | None], ...] = ()
    projected = bool(trace.is_projected)
    warnings_list = [*anchor_warnings, *trace.warnings]
    if is_bound_historical and adapter._historical is not None:
        report = adapter._historical.report(due)
        versions = report.calendar_versions
        projected = projected or report.is_projected
        for warn in report.warnings:
            if warn not in warnings_list:
                warnings_list.append(warn)
    else:
        versions = (
            (
                adapter.calendar_id,
                None if adapter.version is None else str(adapter.version),
            ),
        )

    if not allow_projected and projected:
        raise UnconfirmedCalendarError(
            "Settlement due date depends on unconfirmed/projected payment calendar dates; set allow_projected=True."
        )

    ev_type = SettlementEventType.from_wire(event_type)
    resolved_event_id = (
        event_id or f"{adapter.calendar_id}:{ev_type.value}:{due.isoformat()}"
    )
    prov = provenance or (
        CalendarProvenance(
            source=adapter.calendar_id,
            source_id=adapter.calendar_id,
            status=CalendarStatus.PROJECTED if projected else CalendarStatus.CONFIRMED,
            published_at=cutoff,
        )
        if is_bound_historical or cutoff is not None
        else getattr(adapter, "provenance", None)
    )
    return SettlementPaymentEvent(
        event_id=resolved_event_id,
        event_type=ev_type,
        payment_date=SettlementDate(due),
        anchor_kind=resolved_anchor.kind,
        scheduled_anchor_date=scheduled_anchor_date,
        effective_anchor_date=effective_anchor_date,
        publication_date=resolved_anchor.publication_date,
        shifted_by_late_publication=shifted_by_pub,
        unadjusted_payment_date=unadjusted_due,
        holiday_adjustment=rule.holiday_adjustment,
        counting_basis=rule.counting_basis,
        payment_calendar_id=adapter.calendar_id,
        calendar_versions=versions,
        as_of=cutoff,
        recorded_as_of=_to_instant(recorded_as_of),
        publication_timestamp=resolved_anchor.publication_timestamp,
        is_projected=projected,
        adjustment_trace=trace,
        warnings=tuple(warnings_list),
        anchor_reference_id=resolved_anchor.reference_id,
        spec_id=spec_id,
        provenance=prov,
    )


def resolve_final_cash_settlement(
    anchor: Any,
    *,
    settlement_business_days: int | None = 2,
    lag_rule: SettlementLagRule | None = None,
    holiday_adjustment: BusinessDayConvention | str = BusinessDayConvention.FOLLOWING,
    late_publication_policy: LatePublicationPolicy
    | str = LatePublicationPolicy.KEEP_SCHEDULED,
    anchor_kind: SettlementAnchorKind | str = SettlementAnchorKind.FINAL_FIXING,
    **options: Any,
) -> SettlementPaymentEvent:
    """Resolve a final cash-settlement payment date (default: T+2 settlement business days after final fixing)."""
    if "spec" in options:
        return resolve_payment_date(anchor, **options)
    rule = lag_rule or SettlementLagRule(
        counting_basis=SettlementCountingBasis.SETTLEMENT_BUSINESS_DAYS,
        offset=settlement_business_days or 0,
        holiday_adjustment=BusinessDayConvention.from_wire(holiday_adjustment),
        late_publication_policy=LatePublicationPolicy.from_wire(
            late_publication_policy
        ),
    )
    resolved_kind = anchor.kind if isinstance(anchor, SettlementAnchor) else anchor_kind
    return resolve_payment_date(
        anchor,
        lag_rule=rule,
        anchor_kind=resolved_kind,
        event_type=SettlementEventType.FINAL_CASH_SETTLEMENT,
        **options,
    )


def resolve_invoice_due_date(
    anchor: Any,
    *,
    day_of_following_month: int | None = None,
    month_offset: int = 1,
    settlement_business_days: int | None = None,
    calendar_days: int | None = None,
    holiday_adjustment: BusinessDayConvention
    | str = BusinessDayConvention.MODIFIED_FOLLOWING,
    end_of_month_policy: EndOfMonthPolicy | str = EndOfMonthPolicy.CLAMP,
    anchor_kind: SettlementAnchorKind
    | str = SettlementAnchorKind.END_OF_DELIVERY_MONTH,
    lag_rule: SettlementLagRule | None = None,
    **options: Any,
) -> SettlementPaymentEvent:
    """Resolve a physical commodity invoice payment due date.

    Requires explicit invoice terms or a named SettlementRuleSpec. Supports
    a specified calendar day of the following month, a settlement business-day lag, or a calendar-day
    lag (e.g., Net 30) from delivery month end or invoice date.
    """
    if "spec" in options:
        if any(
            v is not None
            for v in (
                lag_rule,
                day_of_following_month,
                settlement_business_days,
                calendar_days,
            )
        ):
            raise ValueError(
                "Pass either a named SettlementRuleSpec or explicit invoice terms."
            )
        return resolve_payment_date(anchor, **options)
    if lag_rule is None:
        if sum(v is not None for v in (settlement_business_days, calendar_days)) > 1:
            raise ValueError(
                "Specify at most one of settlement_business_days or calendar_days."
            )
        if settlement_business_days is not None:
            lag_rule = SettlementLagRule(
                counting_basis=SettlementCountingBasis.SETTLEMENT_BUSINESS_DAYS,
                offset=settlement_business_days or 0,
                holiday_adjustment=BusinessDayConvention.from_wire(holiday_adjustment),
            )
        elif calendar_days is not None:
            lag_rule = SettlementLagRule(
                counting_basis=SettlementCountingBasis.CALENDAR_DAYS,
                offset=calendar_days,
                holiday_adjustment=BusinessDayConvention.from_wire(holiday_adjustment),
            )
        else:
            if day_of_following_month is None:
                raise ValueError(
                    "Specify day_of_following_month, settlement_business_days, calendar_days, or lag_rule."
                )
            lag_rule = SettlementLagRule(
                counting_basis=SettlementCountingBasis.DAY_OF_FOLLOWING_MONTH,
                day_of_month=day_of_following_month,
                month_offset=month_offset,
                holiday_adjustment=BusinessDayConvention.from_wire(holiday_adjustment),
                end_of_month_policy=EndOfMonthPolicy.from_wire(end_of_month_policy),
            )
    resolved_kind = anchor.kind if isinstance(anchor, SettlementAnchor) else anchor_kind
    return resolve_payment_date(
        anchor,
        lag_rule=lag_rule,
        anchor_kind=resolved_kind,
        event_type=SettlementEventType.PHYSICAL_INVOICE_DUE,
        **options,
    )


def generate_settlement_schedule(
    anchors: Sequence[Any],
    *,
    spec: SettlementRuleSpec | None = None,
    schedule_id: str | None = None,
    contract_id: str | None = None,
    payment_leg_ids: Sequence[str] | None = None,
    event_type: SettlementEventType | str = SettlementEventType.PERIODIC_SWAP_PAYMENT,
    lag_rule: SettlementLagRule | None = None,
    anchor_kind: SettlementAnchorKind | str | None = None,
    payment_calendar: Any = None,
    registry: CalendarRegistry | None = None,
    calendar_id: str | None = None,
    **options: Any,
) -> SettlementSchedule:
    """Generate a chronological schedule of contractual settlement payment events."""
    anchor_seq = tuple(anchors)
    if not anchor_seq:
        raise ValueError(
            "Settlement schedule requires at least one contractual anchor."
        )

    if schedule_id is None and contract_id is None:
        raise ValueError(
            "Settlement schedules require contract_id or an explicit schedule_id."
        )
    if schedule_id is not None:
        schedule_id = _require_non_empty_text(schedule_id, "schedule_id")
    if contract_id is not None:
        contract_id = _require_non_empty_text(contract_id, "contract_id")
    if spec is not None and lag_rule is not None:
        raise ValueError(
            "Pass either a named SettlementRuleSpec or an explicit lag_rule."
        )
    if (
        spec is not None
        and anchor_kind is not None
        and SettlementAnchorKind.from_wire(anchor_kind) != spec.anchor_kind
    ):
        raise ValueError("Anchor kind conflicts with the named settlement rule.")
    if (
        spec is not None
        and calendar_id is not None
        and spec.payment_calendar_id is not None
        and calendar_id != spec.payment_calendar_id
    ):
        raise InvalidCalendarError(
            "Payment calendar identifier conflicts with the named settlement rule."
        )
    effective_rule = (
        spec.lag_rule if spec is not None else (lag_rule or SettlementLagRule())
    )
    effective_event = (
        spec.event_type
        if spec is not None
        else SettlementEventType.from_wire(event_type)
    )
    effective_kind = spec.anchor_kind if spec is not None else anchor_kind
    effective_cid = (
        spec.payment_calendar_id if spec is not None else None
    ) or calendar_id
    effective_spec_id = (
        spec.spec_id if spec is not None else options.pop("spec_id", None)
    )

    resolved_anchors = tuple(
        resolve_settlement_anchor(
            item, kind=effective_kind, timezone_name=options.get("timezone_name")
        )
        for item in anchor_seq
    )
    legs = (
        tuple(payment_leg_ids)
        if payment_leg_ids is not None
        else tuple(
            sha256(
                f"{a.kind.value}|{a.scheduled_date}|{a.reference_id or ''}".encode()
            ).hexdigest()[:20]
            for a in resolved_anchors
        )
    )
    legs = tuple(_require_non_empty_text(leg, "payment_leg_id") for leg in legs)
    if len(legs) != len(anchor_seq) or len(set(legs)) != len(legs):
        raise ValueError(
            "Provide a distinct stable payment_leg_id for each settlement anchor."
        )
    identity = schedule_id or ":".join(
        filter(
            None,
            (
                quote(contract_id or "", safe=""),
                quote(effective_spec_id or "", safe=""),
                effective_event.value,
                sha256("|".join(sorted(legs)).encode()).hexdigest()[:20],
            ),
        )
    )
    if schedule_id is not None and contract_id is not None:
        identity = f"{quote(contract_id, safe='')}:{quote(schedule_id, safe='')}"
    events: list[SettlementPaymentEvent] = []
    warnings: list[str] = []
    for idx, item in enumerate(anchor_seq):
        item_kind = (
            effective_kind
            if effective_kind is not None
            else (item.kind if isinstance(item, SettlementAnchor) else None)
        )
        ev = resolve_payment_date(
            item,
            lag_rule=effective_rule,
            anchor_kind=item_kind,
            event_type=effective_event,
            event_id=f"{identity}:{quote(legs[idx], safe='')}",
            spec_id=effective_spec_id,
            payment_calendar=payment_calendar,
            registry=registry,
            calendar_id=effective_cid,
            **options,
        )
        events.append(ev)
        for warn in ev.warnings:
            if warn not in warnings:
                warnings.append(warn)

    cal_id = events[0].payment_calendar_id
    return SettlementSchedule(
        schedule_id=identity,
        events=tuple(events),
        payment_calendar_id=cal_id,
        contract_id=contract_id,
        spec_id=effective_spec_id,
        as_of=events[0].as_of,
        recorded_as_of=events[0].recorded_as_of,
        is_projected=any(ev.is_projected for ev in events),
        warnings=tuple(warnings),
    )


def generate_periodic_swap_settlement_schedule(
    periods_or_fixings: Sequence[Any],
    *,
    settlement_business_days: int | None = None,
    lag_rule: SettlementLagRule | None = None,
    holiday_adjustment: BusinessDayConvention | str = BusinessDayConvention.FOLLOWING,
    late_publication_policy: LatePublicationPolicy
    | str = LatePublicationPolicy.KEEP_SCHEDULED,
    anchor_kind: SettlementAnchorKind | str | None = None,
    **options: Any,
) -> SettlementSchedule:
    """Resolve periodic payments using explicit lag terms or a named contractual rule."""
    if "spec" in options:
        if lag_rule is not None or settlement_business_days is not None:
            raise ValueError(
                "Pass either a named SettlementRuleSpec or explicit periodic payment terms."
            )
        return generate_settlement_schedule(
            periods_or_fixings, anchor_kind=anchor_kind, **options
        )
    if lag_rule is None and settlement_business_days is None:
        raise ValueError(
            "Explicit settlement terms or a named SettlementRuleSpec are required."
        )
    rule = lag_rule or SettlementLagRule(
        counting_basis=SettlementCountingBasis.SETTLEMENT_BUSINESS_DAYS,
        offset=settlement_business_days or 0,
        holiday_adjustment=BusinessDayConvention.from_wire(holiday_adjustment),
        late_publication_policy=LatePublicationPolicy.from_wire(
            late_publication_policy
        ),
    )
    return generate_settlement_schedule(
        periods_or_fixings,
        event_type=SettlementEventType.PERIODIC_SWAP_PAYMENT,
        lag_rule=rule,
        anchor_kind=anchor_kind,
        **options,
    )


# ---------------------------------------------------------------------------
# Versioned reference-data interpreter (reusing reference.py ledger)
# ---------------------------------------------------------------------------


_REFERENCE_SETTLEMENT_KEYS = frozenset(
    {
        "event_type",
        "anchor_kind",
        "counting_basis",
        "offset",
        "day_of_month",
        "month_offset",
        "holiday_adjustment",
        "end_of_month_policy",
        "anchor_adjustment",
        "late_publication_policy",
        "use_adjusted_anchor",
        "payment_calendar_id",
        "payment_date",
    }
)


def resolve_reference_settlement_rule(
    entity_id: str,
    applicability_date: date,
    *,
    anchor: Any = None,
    contract_id: str | None = None,
    ledger: Any = None,
    payment_calendar: Any = None,
    registry: CalendarRegistry | None = None,
    targets: Mapping[str, str] | None = None,
    timezone_name: str | None = None,
    **query: Any,
) -> ReferenceCalculation:
    """Resolve a historical versioned payment rule from a :class:`ReferenceLedger`.

    Enforces ``as_of``, ``recorded_as_of``, ``allow_projected``, and ``knowledge``
    cutoffs via ``lookup_reference_rule`` and evaluates the due date against
    the referenced or explicitly supplied payment calendar.
    """
    merged_targets = dict(targets or {})
    if contract_id is not None:
        merged_targets.setdefault("contract_id", contract_id)
    resolution = lookup_reference_rule(
        entity_id,
        ledger=ledger,
        applicability={
            "calendar_date": _require_date(applicability_date, "applicability_date")
        },
        targets=merged_targets or None,
        **query,
    )
    data = resolution.value
    unknown_keys = set(data) - _REFERENCE_SETTLEMENT_KEYS
    if unknown_keys:
        raise ValueError(
            f"Unknown settlement reference-rule fields: {sorted(unknown_keys)}."
        )

    allow_projected = bool(query.get("allow_projected", False))
    event_type = SettlementEventType.from_wire(
        data.get("event_type", SettlementEventType.FINAL_CASH_SETTLEMENT.value)
    )
    anchor_kind = SettlementAnchorKind.from_wire(
        data.get("anchor_kind", SettlementAnchorKind.EXPLICIT_DATE.value)
    )
    cal_id = data.get("payment_calendar_id")
    actual_id = (
        payment_calendar
        if isinstance(payment_calendar, str)
        else getattr(payment_calendar, "calendar_id", None)
        or getattr(getattr(payment_calendar, "definition", None), "calendar_id", None)
    )
    if cal_id is not None and actual_id is not None and cal_id != actual_id:
        raise InvalidCalendarError(
            f"Payment calendar identity {actual_id!r} conflicts with rule calendar {cal_id!r}."
        )

    if "payment_date" in data:
        explicit_due = date.fromisoformat(str(data["payment_date"]))
        _validate_anchor_cutoff(anchor, resolution.as_of)
        resolved_anchor = resolve_settlement_anchor(
            anchor or applicability_date, kind=anchor_kind, timezone_name=timezone_name
        )
        record = resolution.records[-1]
        prov = CalendarProvenance(
            source=record.source.issuer,
            source_id=record.source.source_id,
            source_name=record.source.issuer,
            source_url=record.source.url,
            document_title=record.source.document,
            document_section=record.source.section,
            published_at=record.public_from(),
            status=CalendarStatus.PROJECTED
            if resolution.is_projected
            else CalendarStatus.CONFIRMED,
        )
        ev = SettlementPaymentEvent(
            event_id=f"{contract_id or entity_id}:{entity_id}:{event_type.value}:{explicit_due.isoformat()}",
            event_type=event_type,
            payment_date=SettlementDate(explicit_due),
            anchor_kind=resolved_anchor.kind,
            scheduled_anchor_date=resolved_anchor.scheduled_date,
            effective_anchor_date=resolved_anchor.scheduled_date,
            publication_date=resolved_anchor.publication_date,
            shifted_by_late_publication=False,
            unadjusted_payment_date=explicit_due,
            holiday_adjustment=BusinessDayConvention.UNADJUSTED,
            counting_basis=SettlementCountingBasis.ANCHOR_DATE,
            payment_calendar_id=str(cal_id or entity_id),
            as_of=resolution.as_of,
            recorded_as_of=resolution.recorded_as_of,
            publication_timestamp=resolved_anchor.publication_timestamp,
            is_projected=resolution.is_projected,
            warnings=resolution.warnings,
            provenance=prov,
        )
        return ReferenceCalculation(ev, resolution)

    rule = SettlementLagRule(
        counting_basis=SettlementCountingBasis.from_wire(
            data.get(
                "counting_basis", SettlementCountingBasis.SETTLEMENT_BUSINESS_DAYS.value
            )
        ),
        offset=data.get("offset", 0),
        day_of_month=data.get("day_of_month"),
        month_offset=data.get("month_offset", 1),
        holiday_adjustment=BusinessDayConvention.from_wire(
            data.get("holiday_adjustment", BusinessDayConvention.FOLLOWING.value)
        ),
        end_of_month_policy=EndOfMonthPolicy.from_wire(
            data.get("end_of_month_policy", EndOfMonthPolicy.CLAMP.value)
        ),
        anchor_adjustment=BusinessDayConvention.from_wire(
            data.get("anchor_adjustment", BusinessDayConvention.UNADJUSTED.value)
        ),
        late_publication_policy=LatePublicationPolicy.from_wire(
            data.get(
                "late_publication_policy", LatePublicationPolicy.KEEP_SCHEDULED.value
            )
        ),
        use_adjusted_anchor=data.get("use_adjusted_anchor", True),
        rule_id=entity_id,
    )
    if payment_calendar is None and registry is None and cal_id is not None:
        raise HistoricalDataUnavailableError(
            f"Settlement reference rule {entity_id!r} references payment calendar {cal_id!r}, which requires a CalendarRegistry or payment_calendar."
        )
    ev = resolve_payment_date(
        anchor if anchor is not None else applicability_date,
        lag_rule=rule,
        anchor_kind=anchor_kind,
        timezone_name=timezone_name,
        event_type=event_type,
        event_id=f"{contract_id or entity_id}:{entity_id}:{event_type.value}:{applicability_date.isoformat()}",
        payment_calendar=payment_calendar,
        registry=registry,
        calendar_id=cal_id,
        as_of=resolution.as_of,
        recorded_as_of=resolution.recorded_as_of,
        allow_projected=allow_projected,
        unknown_publication="raise",
    )
    return ReferenceCalculation(ev, resolution)


__all__ = (
    "SETTLEMENT_ENUMS",
    "LatePublicationPolicy",
    "SettlementAnchor",
    "SettlementAnchorKind",
    "SettlementCountingBasis",
    "SettlementEventType",
    "SettlementLagRule",
    "SettlementPaymentEvent",
    "SettlementRuleSpec",
    "SettlementSchedule",
    "generate_periodic_swap_settlement_schedule",
    "generate_settlement_schedule",
    "resolve_final_cash_settlement",
    "resolve_invoice_due_date",
    "resolve_payment_date",
    "resolve_reference_settlement_rule",
    "resolve_settlement_anchor",
)
