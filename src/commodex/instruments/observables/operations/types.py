"""Immutable shared types, vocabularies, and validation helpers for operational observables (Section 23).

Operational events (such as outages or interruptions) represent externally supplied
technical/operational facts and must NEVER be equated with legally established
force majeure events without explicit contractual determination.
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
from ..types import ObservationWindow

__all__ = (
    "FacilityKind",
    "OperatingState",
    "MaintenanceKind",
    "OperationalOutageKind",
    "InterruptionKind",
    "ForceMajeureClaimStatus",
    "DispatchDirection",
    "RampDirection",
    "CurtailmentReason",
    "BalancingDirection",
    "OperationalConstraintKind",
    "ServiceMetricKind",
    "OperationalObservation",
)

_ZERO = Decimal("0")


class FacilityKind(StrEnum):
    """Category of physical asset or operational facility."""

    POWER_PLANT = "power_plant"
    RENEWABLE_GENERATOR = "renewable_generator"
    BATTERY_STORAGE = "battery_storage"
    GAS_STORAGE = "gas_storage"
    PIPELINE = "pipeline"
    TRANSMISSION_ASSET = "transmission_asset"
    LNG_TERMINAL = "lng_terminal"
    REFINERY = "refinery"
    PROCESSING_PLANT = "processing_plant"
    SMELTER_OR_MINE = "smelter_or_mine"
    TERMINAL = "terminal"
    CUSTOM = "custom"


class OperatingState(StrEnum):
    """Externally reported operating status of a facility or unit."""

    ONLINE = "online"
    OFFLINE = "offline"
    STARTING_UP = "starting_up"
    SHUTTING_DOWN = "shutting_down"
    HOT_STANDBY = "hot_standby"
    COLD_STANDBY = "cold_standby"
    DERATED = "derated"
    MAINTENANCE = "maintenance"
    OUTAGE = "outage"
    TESTING = "testing"
    CURTAILED = "curtailed"


class MaintenanceKind(StrEnum):
    """Classification of facility maintenance activity."""

    SCHEDULED = "scheduled"
    UNSCHEDULED = "unscheduled"
    TURNAROUND = "turnaround"
    INSPECTION = "inspection"
    PREVENTIVE = "preventive"
    CORRECTIVE = "corrective"


class OperationalOutageKind(StrEnum):
    """Technical classification of an externally supplied operational outage."""

    PLANNED = "planned"
    UNPLANNED = "unplanned"
    FORCED = "forced"
    PARTIAL = "partial"
    FULL = "full"
    AMBIENT_OR_EXTERNAL = "ambient_or_external"


class InterruptionKind(StrEnum):
    """Classification of an operational service interruption."""

    FIRM_SERVICE_INTERRUPTION = "firm_service_interruption"
    INTERRUPTIBLE_CURTAILMENT = "interruptible_curtailment"
    NETWORK_CONSTRAINT = "network_constraint"
    UPSTREAM_SUPPLY_LOSS = "upstream_supply_loss"
    DOWNSTREAM_OFFTAKE_LOSS = "downstream_offtake_loss"
    SAFETY_SHUTDOWN = "safety_shutdown"
    OTHER = "other"


class ForceMajeureClaimStatus(StrEnum):
    """Explicit separation between operational outage observation and legal force majeure determination.

    An operational outage observation defaults to ``NOT_DETERMINED``; legal force majeure
    can only be marked ``CONTRACTUALLY_DETERMINED`` with an explicit contractual determination reference.
    """

    NOT_DETERMINED = "not_determined"
    NOT_APPLICABLE = "not_applicable"
    CLAIMED_BY_OPERATOR = "claimed_by_operator"
    DISPUTED = "disputed"
    REJECTED = "rejected"
    CONTRACTUALLY_DETERMINED = "contractually_determined"


class DispatchDirection(StrEnum):
    """Direction of a dispatch instruction or metered dispatch."""

    GENERATION = "generation"
    CONSUMPTION = "consumption"
    INJECTION = "injection"
    WITHDRAWAL = "withdrawal"
    UPWARD = "upward"
    DOWNWARD = "downward"


class RampDirection(StrEnum):
    """Direction of an output or flow ramp rate."""

    RAMP_UP = "ramp_up"
    RAMP_DOWN = "ramp_down"
    BIDIRECTIONAL = "bidirectional"


class CurtailmentReason(StrEnum):
    """Externally reported cause of operational curtailment."""

    GRID_CONGESTION = "grid_congestion"
    SYSTEM_SECURITY = "system_security"
    NEGATIVE_PRICING = "negative_pricing"
    ECONOMIC_DISPATCH = "economic_dispatch"
    MAINTENANCE = "maintenance"
    ENVIRONMENTAL_OR_NOISE = "environmental_or_noise"
    OVERSUPPLY = "oversupply"
    OTHER = "other"


class BalancingDirection(StrEnum):
    """Direction of a grid or pipeline balancing action."""

    UPWARD = "upward"
    DOWNWARD = "downward"
    BUY = "buy"
    SELL = "sell"
    INJECT = "inject"
    WITHDRAW = "withdraw"


class OperationalConstraintKind(StrEnum):
    """Category of dynamic operational facility constraint."""

    MIN_STABLE_LOAD = "min_stable_load"
    MAX_OUTPUT = "max_output"
    MIN_UP_TIME = "min_up_time"
    MIN_DOWN_TIME = "min_down_time"
    RAMP_LIMIT = "ramp_limit"
    PRESSURE_LIMIT = "pressure_limit"
    TEMPERATURE_LIMIT = "temperature_limit"
    EMISSIONS_CAP = "emissions_cap"
    INVENTORY_BOUND = "inventory_bound"
    CUSTOM = "custom"


class ServiceMetricKind(StrEnum):
    """Service-level performance KPI category for infrastructure/tolling agreements."""

    AVAILABILITY = "availability"
    RELIABILITY = "reliability"
    NOMINATION_FULFILMENT = "nomination_fulfilment"
    DISPATCH_ACCURACY = "dispatch_accuracy"
    RESPONSE_TIME = "response_time"
    THROUGHPUT_DELIVERY = "throughput_delivery"
    PRESSURE_COMPLIANCE = "pressure_compliance"
    HEAT_RATE_COMPLIANCE = "heat_rate_compliance"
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


def _unit_ratio(value: Decimal | int | str, name: str) -> Decimal:
    dec = _non_negative_decimal(value, name)
    if dec > Decimal("1"):
        raise ValueError(f"{name} must be a ratio in [0, 1] (got {dec})")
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
class OperationalObservation:
    """Common immutable base record for externally supplied operational facility observations."""

    observation_id: str
    facility_id: str
    facility_kind: FacilityKind | str = FacilityKind.CUSTOM
    unit_id: str | None = None
    commodity: str | None = None
    interval: ObservationWindow | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    as_of_date: date | None = None
    operator_reference: str | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        object.__setattr__(
            self,
            "facility_kind",
            self.facility_kind if isinstance(self.facility_kind, FacilityKind) else FacilityKind(str(self.facility_kind)),
        )
        object.__setattr__(self, "unit_id", _opt_text(self.unit_id, "unit_id"))
        object.__setattr__(self, "commodity", _opt_text(self.commodity, "commodity"))
        if self.interval is not None and not isinstance(self.interval, ObservationWindow):
            raise TypeError("interval must be an ObservationWindow or None")
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "as_of_date", _opt_date(self.as_of_date, "as_of_date"))
        object.__setattr__(self, "operator_reference", _opt_text(self.operator_reference, "operator_reference"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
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
