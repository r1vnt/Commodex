"""Core commercial quantity convention types uniting lot, basis, tolerance, loss, and rounding rules."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ...calendar.types import UTCTimestamp
from ..types import (
    ConventionContext,
    ConventionId,
    ConventionMetadata,
    ConventionReference,
    ConventionVersion,
    EffectivePeriod,
)
from .contract_multiplier import ContractMultiplierRule
from .losses import TransitLossRule
from .lot_size import LotSizeRule
from .measurement_basis import MeasurementBasisConvention, QuantityBasis
from .minimum_quantity import MinimumQuantityRule
from .partial_quantity import PartialQuantityRule
from .rounding import QuantityRoundingRule, round_quantity
from .tolerances import (
    QuantityToleranceBounds,
    QuantityToleranceRule,
    compute_tolerance_bounds,
)

__all__ = [
    "QuantityContext",
    "QuantityConvention",
    "QuantityReference",
]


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


def _exact_date(value: object, name: str) -> date:
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact date")
    return value


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class QuantityReference:
    """Explicit identifier and optional version for a quantity convention."""

    convention_id: ConventionId | str
    version: ConventionVersion | str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        if self.version is not None:
            object.__setattr__(self, "version", ConventionVersion(self.version))

    def to_convention_reference(self) -> ConventionReference:
        return ConventionReference(self.convention_id, self.version)


@dataclass(frozen=True, slots=True)
class QuantityContext:
    """Contextual inputs for resolving or applying a commercial quantity convention."""

    contract_id: str | None = None
    commodity_id: str | None = None
    delivery_location: str | None = None
    measurement_date: date | None = None
    as_of: datetime | None = None
    convention_context: ConventionContext | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for attr in ("contract_id", "commodity_id", "delivery_location"):
            object.__setattr__(self, attr, _opt_text(getattr(self, attr), attr))
        if self.measurement_date is not None:
            _exact_date(self.measurement_date, "measurement_date")
        if self.as_of is not None:
            object.__setattr__(self, "as_of", UTCTimestamp(self.as_of).value)
        if self.convention_context is not None and not isinstance(
            self.convention_context, ConventionContext
        ):
            raise TypeError("convention_context must be a ConventionContext")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class QuantityConvention:
    """Commercial interpretation of commodity quantities (distinct from physical dimensions)."""

    convention_id: ConventionId | str
    version: ConventionVersion | str
    quantity_unit: str
    measurement_basis: MeasurementBasisConvention
    lot_size_rule: LotSizeRule | None = None
    multiplier_rule: ContractMultiplierRule | None = None
    minimum_quantity_rule: MinimumQuantityRule | None = None
    tolerance_rule: QuantityToleranceRule | None = None
    partial_quantity_rule: PartialQuantityRule | None = None
    transit_loss_rule: TransitLossRule | None = None
    rounding_rule: QuantityRoundingRule | None = None
    effective_period: EffectivePeriod = EffectivePeriod()
    metadata: ConventionMetadata = ConventionMetadata()
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "convention_id", ConventionId(self.convention_id))
        object.__setattr__(self, "version", ConventionVersion(self.version))
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        if not isinstance(self.measurement_basis, MeasurementBasisConvention):
            raise TypeError("measurement_basis must be a MeasurementBasisConvention")

        optional_checks = (
            ("lot_size_rule", LotSizeRule),
            ("multiplier_rule", ContractMultiplierRule),
            ("minimum_quantity_rule", MinimumQuantityRule),
            ("tolerance_rule", QuantityToleranceRule),
            ("partial_quantity_rule", PartialQuantityRule),
            ("transit_loss_rule", TransitLossRule),
            ("rounding_rule", QuantityRoundingRule),
        )
        for attr, expected_cls in optional_checks:
            val = getattr(self, attr)
            if val is not None and not isinstance(val, expected_cls):
                raise TypeError(f"{attr} must be a {expected_cls.__name__}")
        if not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        if not isinstance(self.metadata, ConventionMetadata):
            raise TypeError("metadata must be ConventionMetadata")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def reference(self) -> QuantityReference:
        return QuantityReference(self.convention_id, self.version)

    @property
    def basis(self) -> QuantityBasis:
        return cast(QuantityBasis, self.measurement_basis.basis)

    def tolerance_bounds(self, nominal_quantity: Decimal | int) -> QuantityToleranceBounds:
        """Compute ``(min, nominal, max)`` tolerance bounds for ``nominal_quantity``."""
        if self.tolerance_rule is None:
            raise ValueError("QuantityConvention does not define a tolerance_rule")
        return compute_tolerance_bounds(nominal_quantity, self.tolerance_rule)

    def round(self, quantity: Decimal | int) -> Decimal:
        """Round ``quantity`` according to ``rounding_rule`` (or return exact Decimal if unconfigured)."""
        if self.rounding_rule is None:
            return Decimal(quantity) if isinstance(quantity, int) else quantity
        return round_quantity(quantity, self.rounding_rule)
