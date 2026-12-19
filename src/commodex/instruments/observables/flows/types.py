"""Immutable data structures and policies for commodity flow observables (Section 17)."""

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
from ..types import ObservationWindow

__all__ = (
    "FlowMeasurementType",
    "FlowCommodityKind",
    "FlowDirection",
    "GapTreatmentPolicy",
    "ImbalanceConvention",
    "FlowObservation",
    "CumulativeMeterReading",
    "MeterResetEvent",
    "IntervalAnomalyReport",
    "FlowReconciliationReport",
)


class FlowMeasurementType(StrEnum):
    """Dimensionally distinct flow observation types (Section 17.1)."""

    INSTANTANEOUS_RATE = "instantaneous_rate"
    INTERVAL_AVERAGE_RATE = "interval_average_rate"
    INTERVAL_QUANTITY = "interval_quantity"
    DAILY_QUANTITY = "daily_quantity"
    CUMULATIVE_METER = "cumulative_meter"
    NOMINATION = "nomination"
    CONFIRMED_FLOW = "confirmed_flow"
    ALLOCATION = "allocation"
    IMBALANCE = "imbalance"


class FlowCommodityKind(StrEnum):
    """Commodity stream category for continuous flow observables."""

    NATURAL_GAS = "natural_gas"
    POWER = "power"
    CRUDE_OIL = "crude_oil"
    REFINED_PRODUCTS = "refined_products"
    LNG = "lng"
    HYDROGEN = "hydrogen"
    STEAM = "steam"
    CUSTOM = "custom"


class FlowDirection(StrEnum):
    """Operational flow direction at a metering point, pipeline, terminal, or storage facility."""

    ENTRY = "entry"
    EXIT = "exit"
    IMPORT = "import"
    EXPORT = "export"
    INJECTION = "injection"
    WITHDRAWAL = "withdrawal"
    RECEIPT = "receipt"
    DELIVERY = "delivery"
    NET = "net"


class GapTreatmentPolicy(StrEnum):
    """Explicit convention for missing measurement intervals (never silently treats gaps as zero flow)."""

    PROHIBIT_ZERO_ASSUMPTION = "prohibit_zero_assumption"
    FLAG_GAP = "flag_gap"
    AUTHORISED_ZERO_FLOW = "authorised_zero_flow"


class ImbalanceConvention(StrEnum):
    """Contractual sign convention for operational balancing imbalances."""

    ALLOCATION_MINUS_NOMINATION = "allocation_minus_nomination"
    METERED_MINUS_SCHEDULED = "metered_minus_scheduled"
    SUPPLY_MINUS_DEMAND = "supply_minus_demand"
    CUSTOM = "custom"


def _exact_decimal(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


def _opt_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _opt_utc(value: datetime | UTCTimestamp | None, name: str) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    raise TypeError(f"{name} must be a timezone-aware datetime, UTCTimestamp, or None")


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


@dataclass(frozen=True, slots=True, kw_only=True)
class FlowObservation:
    """Immutable flow rate, interval quantity, nomination, allocation, or imbalance observation (Section 17)."""

    flow_id: str
    measurement_type: FlowMeasurementType | str
    value: Decimal
    unit: str
    commodity_kind: FlowCommodityKind | str = FlowCommodityKind.CUSTOM
    direction: FlowDirection | str = FlowDirection.DELIVERY
    interval: ObservationWindow | None = None
    observed_at: datetime | None = None
    gas_day: date | None = None
    facility_id: str | None = None
    location: str | None = None
    meter_id: str | None = None
    is_complete_interval: bool = True
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "flow_id", _text(self.flow_id, "flow_id"))
        mt = FlowMeasurementType(str(self.measurement_type).strip().lower())
        object.__setattr__(self, "measurement_type", mt)
        object.__setattr__(self, "value", _exact_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "commodity_kind", FlowCommodityKind(str(self.commodity_kind).strip().lower()))
        object.__setattr__(self, "direction", FlowDirection(str(self.direction).strip().lower()))
        if self.interval is not None and not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow or None")
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "gas_day", _opt_date(self.gas_day, "gas_day"))
        object.__setattr__(self, "facility_id", _opt_text(self.facility_id, "facility_id"))
        object.__setattr__(self, "location", _opt_text(self.location, "location"))
        object.__setattr__(self, "meter_id", _opt_text(self.meter_id, "meter_id"))
        if type(self.is_complete_interval) is not bool:
            raise TypeError("is_complete_interval must be bool")
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def is_rate(self) -> bool:
        return self.measurement_type in {
            FlowMeasurementType.INSTANTANEOUS_RATE,
            FlowMeasurementType.INTERVAL_AVERAGE_RATE,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class CumulativeMeterReading:
    """Point-in-time cumulative meter totaliser reading (supports counter rollovers and resets)."""

    meter_id: str
    reading_at: datetime
    reading_value: Decimal
    unit: str
    rollover_limit: Decimal | None = None
    source_reference: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "meter_id", _text(self.meter_id, "meter_id"))
        ts = _opt_utc(self.reading_at, "reading_at")
        if ts is None:
            raise ValueError("reading_at is required")
        object.__setattr__(self, "reading_at", ts)
        val = _exact_decimal(self.reading_value, "reading_value")
        if val < Decimal("0"):
            raise ValueError("Cumulative meter reading cannot be negative")
        object.__setattr__(self, "reading_value", val)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        if self.rollover_limit is not None:
            rl = _exact_decimal(self.rollover_limit, "rollover_limit")
            if rl <= Decimal("0") or val >= rl:
                raise ValueError("rollover_limit must be strictly greater than reading_value and positive")
            object.__setattr__(self, "rollover_limit", rl)
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class MeterResetEvent:
    """Explicit meter reset or counter rollover event occurring between two cumulative readings."""

    meter_id: str
    reset_at: datetime
    pre_reset_reading: Decimal
    post_reset_reading: Decimal = Decimal("0")
    unit: str
    is_counter_rollover: bool = False
    rollover_limit: Decimal | None = None
    reason: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "meter_id", _text(self.meter_id, "meter_id"))
        ts = _opt_utc(self.reset_at, "reset_at")
        if ts is None:
            raise ValueError("reset_at is required")
        object.__setattr__(self, "reset_at", ts)
        pre = _exact_decimal(self.pre_reset_reading, "pre_reset_reading")
        post = _exact_decimal(self.post_reset_reading, "post_reset_reading")
        if pre < Decimal("0") or post < Decimal("0"):
            raise ValueError("Meter reset readings cannot be negative")
        object.__setattr__(self, "pre_reset_reading", pre)
        object.__setattr__(self, "post_reset_reading", post)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        if type(self.is_counter_rollover) is not bool:
            raise TypeError("is_counter_rollover must be bool")
        if self.rollover_limit is not None:
            rl = _exact_decimal(self.rollover_limit, "rollover_limit")
            if rl <= Decimal("0"):
                raise ValueError("rollover_limit must be positive")
            object.__setattr__(self, "rollover_limit", rl)
        if not isinstance(self.reason, str):
            raise TypeError("reason must be a string")


@dataclass(frozen=True, slots=True, kw_only=True)
class IntervalAnomalyReport:
    """Detected incomplete, duplicate, overlapping, and missing-gap intervals in a flow series."""

    incomplete_indices: tuple[int, ...] = ()
    duplicate_intervals: tuple[ObservationWindow, ...] = ()
    overlapping_pairs: tuple[tuple[ObservationWindow, ObservationWindow], ...] = ()
    gaps: tuple[ObservationWindow, ...] = ()

    @property
    def has_anomalies(self) -> bool:
        return bool(self.incomplete_indices or self.duplicate_intervals or self.overlapping_pairs or self.gaps)


@dataclass(frozen=True, slots=True, kw_only=True)
class FlowReconciliationReport:
    """Reconciliation across nominated, confirmed, metered, and allocated flows in common units."""

    unit: str
    nominated: Decimal | None = None
    confirmed: Decimal | None = None
    metered: Decimal | None = None
    allocated: Decimal | None = None
    metered_vs_confirmed_delta: Decimal | None = None
    allocated_vs_nominated_imbalance: Decimal | None = None
    allocated_vs_metered_delta: Decimal | None = None
