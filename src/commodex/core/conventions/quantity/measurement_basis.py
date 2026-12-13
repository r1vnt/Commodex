"""Commercial quantity measurement bases and externally supplied measurement uncertainty."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import cast

from ...calendar.provenance import freeze_audit_value

__all__ = [
    "MeasurementBasisConvention",
    "MeasurementUncertainty",
    "QuantityBasis",
    "QuantityMeasurement",
]


class QuantityBasis(StrEnum):
    """Commercial measurement basis of a commodity quantity."""

    NOMINAL = "nominal"
    """Stated contractual quantity."""

    ACTUAL = "actual"
    """Physically measured quantity."""

    ACCEPTED = "accepted"
    """Quantity contractually accepted for settlement or invoicing."""

    GROSS = "gross"
    """Quantity before contractual or physical deductions (e.g. tare, BS&W)."""

    NET = "net"
    """Quantity after applicable deductions."""

    DRY = "dry"
    """Moisture-adjusted dry quantity (e.g. dry metric tonnes)."""

    WET = "wet"
    """As-received wet quantity including moisture."""

    STANDARD = "standard"
    """Quantity expressed under specified reference temperature/pressure conditions."""

    ENERGY_EQUIVALENT = "energy_equivalent"
    """Quantity expressed on an energy-equivalent basis (e.g. MMBtu, MWh, GJ)."""


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = False,
    allow_zero: bool = True,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be a Decimal or int")
    result = Decimal(value) if isinstance(value, int) else value
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if not allow_negative and result < 0:
        raise ValueError(f"{name} cannot be negative")
    if not allow_zero and result == 0:
        raise ValueError(f"{name} must be non-zero")
    return result


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class MeasurementUncertainty:
    """Externally supplied measurement uncertainty metadata (never fabricated internally)."""

    absolute_uncertainty: Decimal | None = None
    relative_uncertainty: Decimal | None = None
    quantity_unit: str | None = None
    confidence_level: Decimal | None = None
    standard_reference: str | None = None
    source: str | None = None

    def __post_init__(self) -> None:
        if self.absolute_uncertainty is None and self.relative_uncertainty is None:
            raise ValueError(
                "MeasurementUncertainty requires absolute_uncertainty, relative_uncertainty, or both"
            )
        if self.absolute_uncertainty is not None:
            object.__setattr__(
                self,
                "absolute_uncertainty",
                _decimal(self.absolute_uncertainty, "absolute_uncertainty", allow_negative=False),
            )
        if self.relative_uncertainty is not None:
            object.__setattr__(
                self,
                "relative_uncertainty",
                _decimal(self.relative_uncertainty, "relative_uncertainty", allow_negative=False),
            )
        object.__setattr__(self, "quantity_unit", _opt_text(self.quantity_unit, "quantity_unit"))
        if self.confidence_level is not None:
            conf = _decimal(
                self.confidence_level, "confidence_level", allow_negative=False, allow_zero=False
            )
            if conf >= Decimal(1):
                raise ValueError("confidence_level must be strictly less than 1 (e.g. Decimal('0.95'))")
            object.__setattr__(self, "confidence_level", conf)
        object.__setattr__(
            self, "standard_reference", _opt_text(self.standard_reference, "standard_reference")
        )
        object.__setattr__(self, "source", _opt_text(self.source, "source"))


@dataclass(frozen=True, slots=True)
class MeasurementBasisConvention:
    """Contractual specification of the quantity measurement basis and reference conditions."""

    basis: QuantityBasis | str
    quantity_unit: str
    reference_conditions: str | None = None
    energy_basis: str | None = None
    moisture_adjustment_required: bool = False
    deductions_applied: tuple[str, ...] = ()
    description: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        basis = QuantityBasis(self.basis)
        object.__setattr__(self, "basis", basis)
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(
            self, "reference_conditions", _opt_text(self.reference_conditions, "reference_conditions")
        )
        object.__setattr__(self, "energy_basis", _opt_text(self.energy_basis, "energy_basis"))
        if type(self.moisture_adjustment_required) is not bool:
            raise TypeError("moisture_adjustment_required must be a bool")
        if isinstance(self.deductions_applied, str):
            raise TypeError("deductions_applied must be a sequence of deduction labels")
        object.__setattr__(
            self, "deductions_applied", tuple(_text(d, "deductions_applied") for d in self.deductions_applied)
        )
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class QuantityMeasurement:
    """Commercial quantity record tagged with its basis and optional external uncertainty."""

    value: Decimal
    quantity_unit: str
    basis: QuantityBasis | str
    uncertainty: MeasurementUncertainty | None = None
    certificate_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", _decimal(self.value, "value", allow_negative=False))
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "basis", QuantityBasis(self.basis))
        if self.uncertainty is not None and not isinstance(self.uncertainty, MeasurementUncertainty):
            raise TypeError("uncertainty must be a MeasurementUncertainty")
        object.__setattr__(
            self,
            "certificate_reference",
            _opt_text(self.certificate_reference, "certificate_reference"),
        )
