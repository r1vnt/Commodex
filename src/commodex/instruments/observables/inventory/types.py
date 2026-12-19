"""Immutable data structures and vocabularies for commodity inventory observables (Section 20)."""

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
    "InventoryCategory",
    "InventoryLossKind",
    "InventoryObservation",
    "InventoryChangeObservation",
    "InventoryLossObservation",
    "StockReportRecord",
    "StorageLevelObservation",
    "InventoryReconciliationResult",
)

_ZERO = Decimal("0")


class InventoryCategory(StrEnum):
    """Inventory observable classifications covering Section 20.1."""

    OPENING = "opening"
    CLOSING = "closing"
    WORKING = "working"
    CUSHION = "cushion"
    AVAILABLE = "available"
    RESERVED = "reserved"
    STRATEGIC = "strategic"
    ON_WARRANT = "on_warrant"
    OFF_WARRANT = "off_warrant"
    IN_TRANSIT = "in_transit"
    TOTAL = "total"
    CUSTOM = "custom"


class InventoryLossKind(StrEnum):
    """Recognised physical storage or handling loss classification."""

    EVAPORATION = "evaporation"
    BOIL_OFF = "boil_off"
    SHRINKAGE = "shrinkage"
    SPILLAGE = "spillage"
    MEASUREMENT_DRIFT = "measurement_drift"
    UNACCOUNTED = "unaccounted"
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


def _exact_date(value: date, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact civil date")
    return value


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


@dataclass(frozen=True, slots=True, kw_only=True)
class InventoryObservation:
    """Immutable point-in-time commodity inventory observation (Section 20.1)."""

    inventory_id: str
    facility_id: str
    commodity: str
    value: Decimal
    unit: str
    as_of_date: date
    category: InventoryCategory | str = InventoryCategory.WORKING
    observed_at: datetime | None = None
    published_at: datetime | None = None
    location: str | None = None
    warehouse_id: str | None = None
    warrant_reference: str | None = None
    shipment_reference: str | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "inventory_id", _text(self.inventory_id, "inventory_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        object.__setattr__(self, "commodity", _text(self.commodity, "commodity"))
        object.__setattr__(self, "value", _non_negative_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "as_of_date", _exact_date(self.as_of_date, "as_of_date"))
        object.__setattr__(self, "category", InventoryCategory(str(self.category).strip().lower()))
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "location", _opt_text(self.location, "location"))
        object.__setattr__(self, "warehouse_id", _opt_text(self.warehouse_id, "warehouse_id"))
        object.__setattr__(self, "warrant_reference", _opt_text(self.warrant_reference, "warrant_reference"))
        object.__setattr__(self, "shipment_reference", _opt_text(self.shipment_reference, "shipment_reference"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "origin", ObservationOrigin(str(self.origin).strip().lower()))
        object.__setattr__(self, "status", ObservationStatus(str(self.status).strip().lower()))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class InventoryChangeObservation:
    """Signed difference between two comparable inventory observations."""

    change_id: str
    facility_id: str
    commodity: str
    category: InventoryCategory
    start_date: date
    end_date: date
    opening_value: Decimal
    closing_value: Decimal
    change: Decimal
    unit: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "change_id", _text(self.change_id, "change_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        object.__setattr__(self, "commodity", _text(self.commodity, "commodity"))
        object.__setattr__(self, "category", InventoryCategory(str(self.category).strip().lower()))
        sd = _exact_date(self.start_date, "start_date")
        ed = _exact_date(self.end_date, "end_date")
        if ed < sd:
            raise ValueError("end_date cannot precede start_date")
        object.__setattr__(self, "start_date", sd)
        object.__setattr__(self, "end_date", ed)
        object.__setattr__(self, "opening_value", _non_negative_decimal(self.opening_value, "opening_value"))
        object.__setattr__(self, "closing_value", _non_negative_decimal(self.closing_value, "closing_value"))
        object.__setattr__(self, "change", _exact_decimal(self.change, "change"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class InventoryLossObservation:
    """Recognised storage loss ``L`` used in inventory reconciliation."""

    loss_id: str
    facility_id: str
    commodity: str
    value: Decimal
    unit: str
    as_of_date: date
    loss_kind: InventoryLossKind | str = InventoryLossKind.EVAPORATION
    source_reference: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "loss_id", _text(self.loss_id, "loss_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        object.__setattr__(self, "commodity", _text(self.commodity, "commodity"))
        object.__setattr__(self, "value", _non_negative_decimal(self.value, "value"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "as_of_date", _exact_date(self.as_of_date, "as_of_date"))
        object.__setattr__(self, "loss_kind", InventoryLossKind(str(self.loss_kind).strip().lower()))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class StockReportRecord:
    """Periodic externally published warehouse, terminal, or regional stock report."""

    report_id: str
    reporting_agency: str
    as_of_date: date
    published_at: datetime
    observations: tuple[InventoryObservation, ...]
    region: str | None = None
    revision_number: int = 0
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "report_id", _text(self.report_id, "report_id"))
        object.__setattr__(self, "reporting_agency", _text(self.reporting_agency, "reporting_agency"))
        object.__setattr__(self, "as_of_date", _exact_date(self.as_of_date, "as_of_date"))
        pub = _opt_utc(self.published_at, "published_at")
        if pub is None:
            raise ValueError("published_at is required")
        object.__setattr__(self, "published_at", pub)
        obs_t = tuple(self.observations)
        if not obs_t:
            raise ValueError("StockReportRecord requires at least one InventoryObservation")
        if any(not isinstance(o, InventoryObservation) for o in obs_t):
            raise TypeError("observations must contain InventoryObservation instances")
        object.__setattr__(self, "observations", obs_t)
        object.__setattr__(self, "region", _opt_text(self.region, "region"))
        if isinstance(self.revision_number, bool) or not isinstance(self.revision_number, int) or self.revision_number < 0:
            raise ValueError("revision_number must be a non-negative integer")
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))


@dataclass(frozen=True, slots=True, kw_only=True)
class StorageLevelObservation:
    """Facility storage fill level separating working inventory, cushion inventory, and working capacity."""

    storage_level_id: str
    facility_id: str
    commodity: str
    as_of_date: date
    working_inventory: Decimal
    working_capacity: Decimal
    unit: str
    cushion_inventory: Decimal | None = None
    observed_at: datetime | None = None
    source_reference: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "storage_level_id", _text(self.storage_level_id, "storage_level_id"))
        object.__setattr__(self, "facility_id", _text(self.facility_id, "facility_id"))
        object.__setattr__(self, "commodity", _text(self.commodity, "commodity"))
        object.__setattr__(self, "as_of_date", _exact_date(self.as_of_date, "as_of_date"))
        wi = _non_negative_decimal(self.working_inventory, "working_inventory")
        wc = _exact_decimal(self.working_capacity, "working_capacity")
        if wc <= _ZERO:
            raise ValueError("working_capacity must be strictly positive")
        object.__setattr__(self, "working_inventory", wi)
        object.__setattr__(self, "working_capacity", wc)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        if self.cushion_inventory is not None:
            object.__setattr__(
                self, "cushion_inventory", _non_negative_decimal(self.cushion_inventory, "cushion_inventory")
            )
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    @property
    def fill_fraction(self) -> Decimal:
        return self.working_inventory / self.working_capacity

    @property
    def total_inventory(self) -> Decimal:
        return self.working_inventory + (self.cushion_inventory or _ZERO)


@dataclass(frozen=True, slots=True, kw_only=True)
class InventoryReconciliationResult:
    """Reconciliation report for ``I_close = I_open + Q_in - Q_out - L + A`` (never forces observed to calculated)."""

    facility_id: str
    commodity: str
    unit: str
    opening_inventory: Decimal
    inflows: Decimal
    outflows: Decimal
    losses: Decimal
    adjustments: Decimal
    calculated_closing: Decimal
    observed_closing: Decimal
    unexplained_variance: Decimal
    is_reconciled: bool
    tolerance: Decimal = Decimal("0")
