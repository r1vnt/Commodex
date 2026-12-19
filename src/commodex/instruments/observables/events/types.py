"""Immutable shared types, vocabularies, and helpers for non-numerical event observables (Section 27).

Strictly preserves the separation between an externally supplied event observation
and any resulting Lifecycle state transition.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus

__all__ = (
    "EventObservationKind",
    "ConfirmationOutcome",
    "ThresholdDirection",
    "BarrierKind",
    "BarrierMonitoringBasis",
    "DisruptionCategory",
    "OperationalEventKind",
    "DocumentaryEventKind",
    "EventObservation",
)

_ZERO = Decimal("0")


class EventObservationKind(StrEnum):
    """High-level non-numerical event observation categories (Section 27.1)."""

    OCCURRENCE = "occurrence"
    CONFIRMATION = "confirmation"
    THRESHOLD = "threshold"
    BARRIER = "barrier"
    DISRUPTION = "disruption"
    DELIVERY_CONFIRMATION = "delivery_confirmation"
    PAYMENT_CONFIRMATION = "payment_confirmation"
    EXERCISE_CONFIRMATION = "exercise_confirmation"
    SETTLEMENT_CONFIRMATION = "settlement_confirmation"
    REGISTRY_CONFIRMATION = "registry_confirmation"
    OPERATIONAL_EVENT = "operational_event"
    DOCUMENTARY_EVENT = "documentary_event"
    CUSTOM = "custom"


class ConfirmationOutcome(StrEnum):
    """Externally reported confirmation status (an observation, never an obligation discharge)."""

    CONFIRMED = "confirmed"
    PARTIALLY_CONFIRMED = "partially_confirmed"
    PENDING = "pending"
    REJECTED = "rejected"
    DISPUTED = "disputed"
    REVOKED = "revoked"


class ThresholdDirection(StrEnum):
    """Comparison rule for evaluating a parametric or digital threshold trigger."""

    STRICTLY_ABOVE = "strictly_above"
    AT_OR_ABOVE = "at_or_above"
    STRICTLY_BELOW = "strictly_below"
    AT_OR_BELOW = "at_or_below"


class BarrierKind(StrEnum):
    """Contractual barrier classification for barrier-event observations."""

    UP_AND_IN = "up_and_in"
    UP_AND_OUT = "up_and_out"
    DOWN_AND_IN = "down_and_in"
    DOWN_AND_OUT = "down_and_out"
    ONE_TOUCH = "one_touch"
    NO_TOUCH = "no_touch"
    CUSTOM = "custom"


class BarrierMonitoringBasis(StrEnum):
    """Observation basis under which a barrier breach was monitored."""

    CONTINUOUS_TICK = "continuous_tick"
    DAILY_SETTLEMENT = "daily_settlement"
    DAILY_CLOSE = "daily_close"
    INTRADAY_HIGH_LOW = "intraday_high_low"
    DISCRETE_FIXING = "discrete_fixing"
    CUSTOM = "custom"


class DisruptionCategory(StrEnum):
    """Externally reported market, pricing, delivery, or settlement disruption category."""

    PRICE_SOURCE_DISRUPTION = "price_source_disruption"
    TRADING_DISRUPTION = "trading_disruption"
    DELIVERY_DISRUPTION = "delivery_disruption"
    SETTLEMENT_DISRUPTION = "settlement_disruption"
    CLEARING_DISRUPTION = "clearing_disruption"
    BENCHMARK_CESSATION = "benchmark_cessation"
    FORCE_MAJEURE_NOTICE = "force_majeure_notice"
    REGULATORY_OR_SANCTIONS = "regulatory_or_sanctions"
    OTHER = "other"


class OperationalEventKind(StrEnum):
    """Non-numerical operational event categories relevant to capacity and service contracts."""

    SERVICE_INTERRUPTED = "service_interrupted"
    SERVICE_RESTORED = "service_restored"
    FACILITY_TRIP = "facility_trip"
    FACILITY_STARTUP = "facility_startup"
    EMERGENCY_SHUTDOWN = "emergency_shutdown"
    NOMINATION_CUT = "nomination_cut"
    GATE_CLOSURE = "gate_closure"
    INSPECTION_PASSED = "inspection_passed"
    INSPECTION_FAILED = "inspection_failed"
    OTHER = "other"


class DocumentaryEventKind(StrEnum):
    """Non-numerical documentary event categories for physical commodity contracts."""

    BILL_OF_LADING_RECEIVED = "bill_of_lading_received"
    ASSAY_CERTIFICATE_RECEIVED = "assay_certificate_received"
    QUANTITY_CERTIFICATE_RECEIVED = "quantity_certificate_received"
    INVOICE_ISSUED = "invoice_issued"
    INVOICE_RECEIVED = "invoice_received"
    LETTER_OF_CREDIT_OPENED = "letter_of_credit_opened"
    LETTER_OF_CREDIT_AMENDED = "letter_of_credit_amended"
    LETTER_OF_CREDIT_DRAWN = "letter_of_credit_drawn"
    NOTICE_OF_READINESS_RECEIVED = "notice_of_readiness_received"
    CUSTOMS_CLEARED = "customs_cleared"
    TITLE_DOCUMENT_TENDERED = "title_document_tendered"
    DISCREPANCY_NOTIFIED = "discrepancy_notified"
    OTHER = "other"


def _exact_decimal(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


def _non_negative_decimal(value: Decimal | int | str, name: str) -> Decimal:
    dec = _exact_decimal(value, name)
    if dec < _ZERO:
        raise ValueError(f"{name} cannot be negative (got {dec})")
    return dec


def _positive_decimal(value: Decimal | int | str, name: str) -> Decimal:
    dec = _exact_decimal(value, name)
    if dec <= _ZERO:
        raise ValueError(f"{name} must be strictly positive (got {dec})")
    return dec


def _opt_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _req_utc(value: datetime | UTCTimestamp, name: str) -> datetime:
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


def _opt_utc(value: datetime | UTCTimestamp | None, name: str) -> datetime | None:
    if value is None:
        return None
    return _req_utc(value, name)


def _opt_date(value: date | None, name: str) -> date | None:
    if value is None:
        return None
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact civil date or None")
    return value


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


def _normalize_currency(code: str, name: str = "currency") -> str:
    txt = _text(code, name).upper()
    if len(txt) != 3 or not txt.isalpha():
        raise ValueError(f"{name} must be a 3-letter ISO currency code (got {code!r})")
    return txt


@dataclass(frozen=True, slots=True, kw_only=True)
class EventObservation:
    """Common immutable base record for externally supplied non-numerical event observations."""

    event_observation_id: str
    event_kind: EventObservationKind | str
    occurred: bool
    observed_at: datetime
    occurred_at: datetime | None = None
    subject_reference: str | None = None
    contract_reference: str | None = None
    correlation_reference: str | None = None
    source_reference: str | None = None
    published_at: datetime | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_observation_id", _text(self.event_observation_id, "event_observation_id"))
        object.__setattr__(
            self,
            "event_kind",
            self.event_kind if isinstance(self.event_kind, EventObservationKind) else EventObservationKind(str(self.event_kind)),
        )
        if not isinstance(self.occurred, bool):
            raise TypeError("occurred must be a bool")
        object.__setattr__(self, "observed_at", _req_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "occurred_at", _opt_utc(self.occurred_at, "occurred_at"))
        object.__setattr__(self, "subject_reference", _opt_text(self.subject_reference, "subject_reference"))
        object.__setattr__(self, "contract_reference", _opt_text(self.contract_reference, "contract_reference"))
        object.__setattr__(self, "correlation_reference", _opt_text(self.correlation_reference, "correlation_reference"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(
            self,
            "origin",
            self.origin if isinstance(self.origin, ObservationOrigin) else ObservationOrigin(str(self.origin)),
        )
        object.__setattr__(
            self,
            "status",
            self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status)),
        )
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))
