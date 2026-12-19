"""Observed agricultural and bulk warehouse receipt records (Section 26)."""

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
    "WarehouseReceiptObservation",
    "create_warehouse_receipt_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class WarehouseReceiptObservation:
    """Immutable externally supplied agricultural/bulk warehouse receipt or shipping certificate observation."""

    receipt_id: str
    receipt_number: str
    registry_reference: str
    commodity: str
    quantity: Decimal
    unit: str
    facility_or_elevator_location: str
    operator_reference: str | None = None
    grade: str | None = None
    crop_year: str | None = None
    is_negotiable: bool = True
    registry_status: RegistryEntitlementStatus | str = RegistryEntitlementStatus.ACTIVE
    issue_date: date | None = None
    storage_paid_through_date: date | None = None
    holder_reference: str | None = None
    quality_certificate_reference: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "receipt_id", _text(self.receipt_id, "receipt_id"))
        object.__setattr__(self, "receipt_number", _text(self.receipt_number, "receipt_number"))
        object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry_reference"))
        object.__setattr__(self, "commodity", _text(self.commodity, "commodity"))
        object.__setattr__(self, "quantity", _positive_decimal(self.quantity, "quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(
            self,
            "facility_or_elevator_location",
            _text(self.facility_or_elevator_location, "facility_or_elevator_location"),
        )
        object.__setattr__(self, "operator_reference", _opt_text(self.operator_reference, "operator_reference"))
        object.__setattr__(self, "grade", _opt_text(self.grade, "grade"))
        object.__setattr__(self, "crop_year", _opt_text(self.crop_year, "crop_year"))
        if not isinstance(self.is_negotiable, bool):
            raise TypeError("is_negotiable must be a bool")
        object.__setattr__(
            self,
            "registry_status",
            self.registry_status
            if isinstance(self.registry_status, RegistryEntitlementStatus)
            else RegistryEntitlementStatus(str(self.registry_status).strip().lower()),
        )
        object.__setattr__(self, "issue_date", _opt_date(self.issue_date, "issue_date"))
        object.__setattr__(self, "storage_paid_through_date", _opt_date(self.storage_paid_through_date, "storage_paid_through_date"))
        object.__setattr__(self, "holder_reference", _opt_text(self.holder_reference, "holder_reference"))
        object.__setattr__(self, "quality_certificate_reference", _opt_text(self.quality_certificate_reference, "quality_certificate_reference"))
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


def create_warehouse_receipt_observation(
    receipt_id: str,
    *,
    receipt_number: str,
    registry_reference: str,
    commodity: str,
    quantity: Decimal | int | str,
    unit: str,
    facility_or_elevator_location: str,
    **kwargs: Any,
) -> WarehouseReceiptObservation:
    """Create an immutable :class:`WarehouseReceiptObservation`."""
    return WarehouseReceiptObservation(
        receipt_id=receipt_id,
        receipt_number=receipt_number,
        registry_reference=registry_reference,
        commodity=commodity,
        quantity=quantity,  # type: ignore[arg-type]
        unit=unit,
        facility_or_elevator_location=facility_or_elevator_location,
        **kwargs,
    )
