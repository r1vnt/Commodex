"""Observed exchange/metals warehouse warrant records (Section 26)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    RegistryEntitlementStatus,
    _freeze_meta,
    _opt_date,
    _opt_text,
    _opt_utc,
    _positive_decimal,
)

__all__ = (
    "WarehouseWarrantObservation",
    "create_warehouse_warrant_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class WarehouseWarrantObservation:
    """Immutable externally supplied warehouse warrant record (e.g. metals exchange warrant)."""

    warrant_id: str
    warrant_number: str
    registry_reference: str
    commodity: str
    net_weight: Decimal
    unit: str
    warehouse_location: str
    warehouse_operator: str | None = None
    gross_weight: Decimal | None = None
    brand: str | None = None
    grade: str | None = None
    shape: str | None = None
    lot_or_cast_reference: str | None = None
    registry_status: RegistryEntitlementStatus | str = RegistryEntitlementStatus.ON_WARRANT
    rent_paid_to_date: date | None = None
    issue_date: date | None = None
    holder_reference: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "warrant_id", _text(self.warrant_id, "warrant_id"))
        object.__setattr__(self, "warrant_number", _text(self.warrant_number, "warrant_number"))
        object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry_reference"))
        object.__setattr__(self, "commodity", _text(self.commodity, "commodity"))
        net = _positive_decimal(self.net_weight, "net_weight")
        object.__setattr__(self, "net_weight", net)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "warehouse_location", _text(self.warehouse_location, "warehouse_location"))
        object.__setattr__(self, "warehouse_operator", _opt_text(self.warehouse_operator, "warehouse_operator"))
        if self.gross_weight is not None:
            gross = _positive_decimal(self.gross_weight, "gross_weight")
            if gross < net:
                raise ValueError(f"gross_weight ({gross}) cannot be less than net_weight ({net})")
            object.__setattr__(self, "gross_weight", gross)
        object.__setattr__(self, "brand", _opt_text(self.brand, "brand"))
        object.__setattr__(self, "grade", _opt_text(self.grade, "grade"))
        object.__setattr__(self, "shape", _opt_text(self.shape, "shape"))
        object.__setattr__(self, "lot_or_cast_reference", _opt_text(self.lot_or_cast_reference, "lot_or_cast_reference"))
        object.__setattr__(
            self,
            "registry_status",
            self.registry_status
            if isinstance(self.registry_status, RegistryEntitlementStatus)
            else RegistryEntitlementStatus(str(self.registry_status).strip().lower()),
        )
        object.__setattr__(self, "rent_paid_to_date", _opt_date(self.rent_paid_to_date, "rent_paid_to_date"))
        object.__setattr__(self, "issue_date", _opt_date(self.issue_date, "issue_date"))
        object.__setattr__(self, "holder_reference", _opt_text(self.holder_reference, "holder_reference"))
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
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


def create_warehouse_warrant_observation(
    warrant_id: str,
    *,
    warrant_number: str,
    registry_reference: str,
    commodity: str,
    net_weight: Decimal | int | str,
    unit: str,
    warehouse_location: str,
    **kwargs: Any,
) -> WarehouseWarrantObservation:
    """Create an immutable :class:`WarehouseWarrantObservation`."""
    return WarehouseWarrantObservation(
        warrant_id=warrant_id,
        warrant_number=warrant_number,
        registry_reference=registry_reference,
        commodity=commodity,
        net_weight=net_weight,  # type: ignore[arg-type]
        unit=unit,
        warehouse_location=warehouse_location,
        **kwargs,
    )
