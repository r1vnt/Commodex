"""Cargo quantity observations and loaded-vs-outturn reconciliation (Section 22.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.units.conversions import convert as convert_units
from ....core.units.types import Quantity
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    CargoMeasurementBasis,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
    _positive_decimal,
)

__all__ = (
    "CargoObservation",
    "CargoOutturnReconciliation",
    "create_cargo_observation",
    "reconcile_cargo_outturn",
)

_ZERO = Decimal("0")
_HUNDRED = Decimal("100")


@dataclass(frozen=True, slots=True, kw_only=True)
class CargoObservation:
    """Immutable externally supplied physical cargo quantity observation (for invoicing & reconciliation)."""

    cargo_id: str
    shipment_id: str
    commodity: str
    quantity: Decimal
    unit: str
    measurement_basis: CargoMeasurementBasis | str = CargoMeasurementBasis.BILL_OF_LADING
    grade: str | None = None
    parcel_reference: str | None = None
    inspector_reference: str | None = None
    certificate_reference: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "cargo_id", _text(self.cargo_id, "cargo_id"))
        object.__setattr__(self, "shipment_id", _text(self.shipment_id, "shipment_id"))
        object.__setattr__(self, "commodity", _text(self.commodity, "commodity"))
        object.__setattr__(self, "quantity", _non_negative_decimal(self.quantity, "quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(
            self,
            "measurement_basis",
            self.measurement_basis
            if isinstance(self.measurement_basis, CargoMeasurementBasis)
            else CargoMeasurementBasis(str(self.measurement_basis)),
        )
        object.__setattr__(self, "grade", _opt_text(self.grade, "grade"))
        object.__setattr__(self, "parcel_reference", _opt_text(self.parcel_reference, "parcel_reference"))
        object.__setattr__(self, "inspector_reference", _opt_text(self.inspector_reference, "inspector_reference"))
        object.__setattr__(self, "certificate_reference", _opt_text(self.certificate_reference, "certificate_reference"))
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


@dataclass(frozen=True, slots=True, kw_only=True)
class CargoOutturnReconciliation:
    """Explicit comparison between loaded (B/L) cargo quantity and discharged outturn quantity.

    Reports transit gain/loss variance without ever overwriting either original observation.
    """

    shipment_id: str
    loaded_cargo_id: str
    discharged_cargo_id: str
    loaded_quantity: Decimal
    discharged_quantity: Decimal
    variance: Decimal
    variance_pct: Decimal | None
    unit: str
    tolerance_pct: Decimal | None = None
    within_tolerance: bool | None = None


def create_cargo_observation(
    cargo_id: str,
    *,
    shipment_id: str,
    commodity: str,
    quantity: Decimal | int | str,
    unit: str,
    measurement_basis: CargoMeasurementBasis | str = CargoMeasurementBasis.BILL_OF_LADING,
    **kwargs: Any,
) -> CargoObservation:
    """Create an immutable :class:`CargoObservation`."""
    return CargoObservation(
        cargo_id=cargo_id,
        shipment_id=shipment_id,
        commodity=commodity,
        quantity=quantity,  # type: ignore[arg-type]
        unit=unit,
        measurement_basis=measurement_basis,
        **kwargs,
    )


def reconcile_cargo_outturn(
    loaded: CargoObservation,
    discharged: CargoObservation,
    *,
    tolerance_pct: Decimal | int | str | None = None,
) -> CargoOutturnReconciliation:
    """Compare loaded and discharged cargo quantities in ``loaded.unit``, reporting explicit transit variance."""
    if not isinstance(loaded, CargoObservation) or not isinstance(discharged, CargoObservation):
        raise TypeError("loaded and discharged must be CargoObservation instances")
    if loaded.shipment_id != discharged.shipment_id:
        raise ValueError(
            f"Cannot reconcile cargoes from different shipments: {loaded.shipment_id!r} vs {discharged.shipment_id!r}"
        )

    tol = _positive_decimal(tolerance_pct, "tolerance_pct") if tolerance_pct is not None else None

    if discharged.unit.strip().lower() == loaded.unit.strip().lower():
        discharged_aligned = discharged.quantity
    else:
        q = convert_units(Quantity(discharged.quantity, discharged.unit), loaded.unit)
        discharged_aligned = q.magnitude if isinstance(q.magnitude, Decimal) else Decimal(str(q.magnitude))

    variance = discharged_aligned - loaded.quantity
    variance_pct: Decimal | None = None
    within_tol: bool | None = None
    if loaded.quantity > _ZERO:
        variance_pct = (variance / loaded.quantity) * _HUNDRED
        if tol is not None:
            within_tol = abs(variance_pct) <= tol

    return CargoOutturnReconciliation(
        shipment_id=loaded.shipment_id,
        loaded_cargo_id=loaded.cargo_id,
        discharged_cargo_id=discharged.cargo_id,
        loaded_quantity=loaded.quantity,
        discharged_quantity=discharged_aligned,
        variance=variance,
        variance_pct=variance_pct,
        unit=loaded.unit,
        tolerance_pct=tol,
        within_tolerance=within_tol,
    )
