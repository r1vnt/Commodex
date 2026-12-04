"""Semantic quantity wrappers distinguishing physical inventories from financial positions and exposures."""
from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any, ClassVar, Self
import pint

from commodex.core.units.exceptions import InvalidPhysicalStateError
from commodex.core.units.registry import Quantity, Unit, get_active_registry, parse_unit, validate_registry_quantity
from commodex.core.units.validation import _has_negative_magnitude, _safety_QuantitySnapshot, _safety_copy_quantities, _safety_finite_tree


def _is_physical_extent_dimensionality(dimensionality: Any, registry: pint.UnitRegistry) -> bool:
    if dimensionality in (
        registry.kilogram.dimensionality,
        registry.wmt.dimensionality,
        registry.dmt.dimensionality,
        registry.contained_metal_tonne.dimensionality,
        registry.payable_metal_tonne.dimensionality,
        (registry.meter ** 3).dimensionality,
        registry.mole.dimensionality,
    ):
        return True
    return (
        len(dimensionality) == 1
        and "gas_volume" in next(iter(dimensionality))
        and next(iter(dimensionality.values())) == 1
    )


def _construct_quantity(quantity_or_magnitude: Any, unit: str | Unit | None = None) -> Quantity:
    reg = get_active_registry()
    if isinstance(quantity_or_magnitude, pint.Quantity):
        if unit is not None:
            raise TypeError("Do not supply a separate unit when passing a pint.Quantity.")
        validate_registry_quantity(quantity_or_magnitude, registry=reg)
        _safety_finite_tree(quantity_or_magnitude.magnitude, "quantity")
        return _safety_copy_quantities(quantity_or_magnitude)
    if unit is None:
        raise TypeError("unit is required when constructing from a numeric magnitude.")
    _safety_finite_tree(quantity_or_magnitude, "magnitude")
    parsed_unit = parse_unit(unit, registry=reg)
    return reg.Quantity(quantity_or_magnitude, parsed_unit)


class SemanticQuantity(_safety_QuantitySnapshot):
    """Common base for typed physical, position, and risk-exposure quantities."""

    __slots__ = ()
    ALLOWS_NEGATIVE_PHYSICAL: ClassVar[bool] = False
    KIND: ClassVar[str] = "semantic"

    quantity: Quantity

    @property
    def magnitude(self) -> Any:
        return self.quantity.magnitude

    @property
    def units(self) -> Unit:
        return self.quantity.units

    @property
    def dimensionality(self) -> Any:
        return self.quantity.dimensionality

    def with_quantity(self, new_quantity: Quantity) -> Self:
        return replace(self, quantity=new_quantity)  # type: ignore[type-var]

    def to(self, target_unit: str | Unit) -> Self:
        reg = self.quantity._REGISTRY
        parsed = parse_unit(target_unit, registry=reg)
        return self.with_quantity(self.quantity.to(parsed))

    def convert(self, target_unit: str | Unit, **options: Any) -> Any:
        from commodex.core.units.conversions import convert

        return convert(self, target_unit, **options)

    def __neg__(self) -> Self:
        return self.with_quantity(-self.quantity)

    def __abs__(self) -> Self:
        return self.with_quantity(abs(self.quantity))

    def __add__(self, other: Any) -> Self:
        if type(other) is not type(self):
            raise TypeError(f"Cannot add {type(self).__name__} and {type(other).__name__}; convert explicitly first.")
        return self.with_quantity(self.quantity + other.quantity)

    def __sub__(self, other: Any) -> Self:
        if type(other) is not type(self):
            raise TypeError(f"Cannot subtract {type(other).__name__} from {type(self).__name__}; convert explicitly first.")
        return self.with_quantity(self.quantity - other.quantity)

    def __mul__(self, factor: int | float | Decimal) -> Self:
        if isinstance(factor, bool) or not isinstance(factor, (int, float, Decimal)):
            return NotImplemented
        _safety_finite_tree(factor, "scale_factor")
        return self.with_quantity(self.quantity * factor)

    def __rmul__(self, factor: int | float | Decimal) -> Self:
        return self.__mul__(factor)

    def __truediv__(self, divisor: int | float | Decimal) -> Self:
        if isinstance(divisor, bool) or not isinstance(divisor, (int, float, Decimal)):
            return NotImplemented
        _safety_finite_tree(divisor, "divisor")
        if divisor == 0:
            raise ZeroDivisionError("Cannot divide SemanticQuantity by zero.")
        return self.with_quantity(self.quantity / divisor)

    def to_dict(self, *, include_metadata: bool = True) -> dict[str, Any]:
        from commodex.core.units.registry import quantity_to_dict

        payload = quantity_to_dict(self.quantity, include_metadata=include_metadata)
        payload["quantity_kind"] = self.KIND
        return payload


@dataclass(frozen=True, slots=True)
class PhysicalQuantity(SemanticQuantity):
    """Non-negative physical inventory, parcel, custody-transfer, or flow amount."""

    quantity: Quantity
    location: str | None = None
    commodity_id: str | None = None

    ALLOWS_NEGATIVE_PHYSICAL: ClassVar[bool] = False
    KIND: ClassVar[str] = "physical"

    def __init__(
        self,
        quantity: Quantity | int | float | Decimal,
        unit: str | Unit | None = None,
        *,
        location: str | None = None,
        commodity_id: str | None = None,
    ) -> None:
        resolved = _construct_quantity(quantity, unit)
        reg = resolved._REGISTRY
        if _is_physical_extent_dimensionality(resolved.dimensionality, reg) and _has_negative_magnitude(resolved.magnitude):
            raise InvalidPhysicalStateError(
                "PhysicalQuantity cannot have a negative physical mass, volume, or molar amount; "
                "use PositionQuantity or ExposureQuantity for short financial positions."
            )
        object.__setattr__(self, "quantity", resolved)
        object.__setattr__(self, "location", location)
        object.__setattr__(self, "commodity_id", commodity_id)


@dataclass(frozen=True, slots=True)
class PositionQuantity(SemanticQuantity):
    """Signed trading-book or contract position (negative indicates a short position)."""

    quantity: Quantity
    instrument_id: str | None = None
    book: str | None = None

    ALLOWS_NEGATIVE_PHYSICAL: ClassVar[bool] = True
    KIND: ClassVar[str] = "position"

    def __init__(
        self,
        quantity: Quantity | int | float | Decimal,
        unit: str | Unit | None = None,
        *,
        instrument_id: str | None = None,
        book: str | None = None,
    ) -> None:
        resolved = _construct_quantity(quantity, unit)
        object.__setattr__(self, "quantity", resolved)
        object.__setattr__(self, "instrument_id", instrument_id)
        object.__setattr__(self, "book", book)

    @property
    def is_short(self) -> bool:
        return bool(_has_negative_magnitude(self.quantity.magnitude))

    @property
    def is_long(self) -> bool:
        mag = self.quantity.magnitude
        if isinstance(mag, (int, float, Decimal)):
            return mag > 0
        items = mag.tolist() if callable(getattr(mag, "tolist", None)) else list(mag)
        return all(x > 0 for x in items) and bool(items)

    @property
    def is_flat(self) -> bool:
        mag = self.quantity.magnitude
        if isinstance(mag, (int, float, Decimal)):
            return mag == 0
        items = mag.tolist() if callable(getattr(mag, "tolist", None)) else list(mag)
        return all(x == 0 for x in items)

    def abs_physical(self, *, commodity_id: str | None = None) -> PhysicalQuantity:
        """Return the unsigned physical delivery magnitude of this position."""
        return PhysicalQuantity(abs(self.quantity), commodity_id=commodity_id)


@dataclass(frozen=True, slots=True)
class ExposureQuantity(SemanticQuantity):
    """Signed portfolio delta or risk-factor exposure (negative indicates short exposure)."""

    quantity: Quantity
    risk_factor: str | None = None
    horizon: str | None = None

    ALLOWS_NEGATIVE_PHYSICAL: ClassVar[bool] = True
    KIND: ClassVar[str] = "exposure"

    def __init__(
        self,
        quantity: Quantity | int | float | Decimal,
        unit: str | Unit | None = None,
        *,
        risk_factor: str | None = None,
        horizon: str | None = None,
    ) -> None:
        resolved = _construct_quantity(quantity, unit)
        object.__setattr__(self, "quantity", resolved)
        object.__setattr__(self, "risk_factor", risk_factor)
        object.__setattr__(self, "horizon", horizon)

    @property
    def is_short(self) -> bool:
        return bool(_has_negative_magnitude(self.quantity.magnitude))

    @property
    def is_long(self) -> bool:
        mag = self.quantity.magnitude
        if isinstance(mag, (int, float, Decimal)):
            return mag > 0
        items = mag.tolist() if callable(getattr(mag, "tolist", None)) else list(mag)
        return all(x > 0 for x in items) and bool(items)

    def to_position(self, *, instrument_id: str | None = None, book: str | None = None) -> PositionQuantity:
        return PositionQuantity(self.quantity, instrument_id=instrument_id or self.risk_factor, book=book)


__all__ = (
    "ExposureQuantity",
    "PhysicalQuantity",
    "PositionQuantity",
    "Quantity",
    "SemanticQuantity",
    "Unit",
)
