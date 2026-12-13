"""Contractual price differentials for physical commodity settlement.

Physical commodities are commonly priced relative to a benchmark plus or minus
contractual differentials:

    P_physical = P_benchmark + D_location + D_quality + D_delivery + D_contract

Each :class:`PriceDifferential` explicitly declares its category (location,
quality, timing, freight, processing, storage, currency, sustainability, or
custom), its units, and its application mode (additive, multiplicative,
percentage, or custom contractual formula). Additive adjustments enforce unit
consistency against the running price unit rather than silently adding
incompatible units.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import TypeAlias, cast

from ...calendar.provenance import freeze_audit_value
from ..enums import RoundingMode

__all__ = [
    "AppliedDifferential",
    "DifferentialCategory",
    "DifferentialFormula",
    "DifferentialMode",
    "DifferentialPricingResult",
    "PriceDifferential",
    "additive_physical_price",
    "apply_differentials",
]

DifferentialFormula: TypeAlias = Callable[[Decimal, Mapping[str, object]], Decimal]


class DifferentialCategory(StrEnum):
    """Contractual classification of a physical commodity price differential."""

    LOCATION = "location"
    """Crude oil hubs, gas hubs, metals warehouses, and delivery points."""

    QUALITY = "quality"
    """Crude grades, assays, and agricultural quality specifications."""

    TIMING = "timing"
    """Delivery month, roll, or prompt shipment timing differentials."""

    FREIGHT = "freight"
    """Transport and freight rate adjustments."""

    PROCESSING = "processing"
    """Refining, smelting, treatment, and processing charges/adjustments."""

    STORAGE = "storage"
    """Warehouse, tank, and storage adjustments."""

    CURRENCY = "currency"
    """Contractually specified FX rate or currency treatment."""

    SUSTAINABILITY = "sustainability"
    """Certified, low-carbon, or sustainability commodity premiums."""

    CUSTOM = "custom"
    """Bilateral contractual terms not covered by standard categories."""


class DifferentialMode(StrEnum):
    """Mathematical application mode of a contractual price differential."""

    ADDITIVE = "additive"
    """Adds a signed per-unit differential ``P' = P + value`` in matching units."""

    MULTIPLICATIVE = "multiplicative"
    """Multiplies the running price ``P' = P * value`` (e.g. payability or FX factor)."""

    PERCENTAGE = "percentage"
    """Scales the running price by ``P' = P * (1 + value)``."""

    CONTRACTUAL = "contractual"
    """Applies a user-provided contractual pricing callable ``P' = f(P, parameters)``."""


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


def _exact_int(value: object, name: str, *, allow_negative: bool = True) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if not allow_negative and value < 0:
        raise ValueError(f"{name} cannot be negative")
    return value


def _decimal(
    value: object,
    name: str,
    *,
    allow_negative: bool = True,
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


def _round_decimal(
    value: Decimal,
    rounding_mode: RoundingMode | str | None,
    decimal_places: int | None,
) -> Decimal:
    if decimal_places is None:
        return value
    places = _exact_int(decimal_places, "decimal_places", allow_negative=False)
    mode = RoundingMode.HALF_UP if rounding_mode is None else RoundingMode(rounding_mode)
    quantum = Decimal(1) if places == 0 else Decimal(1).scaleb(-places)
    return value.quantize(quantum, rounding=mode.decimal_rounding)


@dataclass(frozen=True, slots=True)
class PriceDifferential:
    """Single contractual differential with explicit category, units, and application mode."""

    category: DifferentialCategory | str
    mode: DifferentialMode | str
    unit: str
    value: Decimal | None = None
    calculator: DifferentialFormula | None = None
    output_unit: str | None = None
    name: str | None = None
    reference: str | None = None
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "category", DifferentialCategory(self.category))
        mode = DifferentialMode(self.mode)
        object.__setattr__(self, "mode", mode)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "output_unit", _opt_text(self.output_unit, "output_unit"))
        object.__setattr__(self, "name", _opt_text(self.name, "name"))
        object.__setattr__(self, "reference", _opt_text(self.reference, "reference"))
        object.__setattr__(self, "parameters", _freeze(self.parameters))

        if mode is DifferentialMode.CONTRACTUAL:
            if self.calculator is None or not callable(self.calculator):
                raise ValueError("CONTRACTUAL differential requires a callable calculator")
            if self.value is not None:
                object.__setattr__(self, "value", _decimal(self.value, "value"))
        else:
            if self.calculator is not None:
                raise ValueError(f"calculator is only permitted for mode='contractual', not {mode.value!r}")
            if self.value is None:
                raise ValueError(f"mode={mode.value!r} requires a numeric value")
            if mode is DifferentialMode.MULTIPLICATIVE:
                object.__setattr__(
                    self,
                    "value",
                    _decimal(self.value, "value", allow_negative=False, allow_zero=False),
                )
            else:
                object.__setattr__(self, "value", _decimal(self.value, "value"))

    @classmethod
    def additive(
        cls,
        category: DifferentialCategory | str,
        value: Decimal | int,
        *,
        unit: str,
        name: str | None = None,
        reference: str | None = None,
        parameters: Mapping[str, object] | None = None,
    ) -> PriceDifferential:
        """Create an additive differential ``P' = P + value`` in explicit ``unit``."""
        return cls(
            category=category,
            mode=DifferentialMode.ADDITIVE,
            unit=unit,
            value=_decimal(value, "value"),
            name=name,
            reference=reference,
            parameters={} if parameters is None else parameters,
        )

    @classmethod
    def multiplicative(
        cls,
        category: DifferentialCategory | str,
        factor: Decimal | int,
        *,
        unit: str = "dimensionless",
        output_unit: str | None = None,
        name: str | None = None,
        reference: str | None = None,
        parameters: Mapping[str, object] | None = None,
    ) -> PriceDifferential:
        """Create a multiplicative differential ``P' = P * factor``."""
        return cls(
            category=category,
            mode=DifferentialMode.MULTIPLICATIVE,
            unit=unit,
            value=_decimal(factor, "factor", allow_negative=False, allow_zero=False),
            output_unit=output_unit,
            name=name,
            reference=reference,
            parameters={} if parameters is None else parameters,
        )

    @classmethod
    def percentage(
        cls,
        category: DifferentialCategory | str,
        rate: Decimal | int,
        *,
        unit: str = "ratio",
        name: str | None = None,
        reference: str | None = None,
        parameters: Mapping[str, object] | None = None,
    ) -> PriceDifferential:
        """Create a percentage differential ``P' = P * (1 + rate)``."""
        return cls(
            category=category,
            mode=DifferentialMode.PERCENTAGE,
            unit=unit,
            value=_decimal(rate, "rate"),
            name=name,
            reference=reference,
            parameters={} if parameters is None else parameters,
        )

    @classmethod
    def contractual(
        cls,
        category: DifferentialCategory | str,
        calculator: DifferentialFormula,
        *,
        unit: str,
        output_unit: str | None = None,
        name: str | None = None,
        reference: str | None = None,
        parameters: Mapping[str, object] | None = None,
    ) -> PriceDifferential:
        """Create a custom contractual differential evaluated via ``calculator(price, parameters)``."""
        return cls(
            category=category,
            mode=DifferentialMode.CONTRACTUAL,
            unit=unit,
            calculator=calculator,
            output_unit=output_unit,
            name=name,
            reference=reference,
            parameters={} if parameters is None else parameters,
        )


@dataclass(frozen=True, slots=True)
class AppliedDifferential:
    """Audit step recording the exact price and unit transition of one differential."""

    category: DifferentialCategory
    mode: DifferentialMode
    unit: str
    input_price: Decimal
    output_price: Decimal
    price_delta: Decimal
    input_unit: str
    output_unit: str
    name: str | None = None
    reference: str | None = None


@dataclass(frozen=True, slots=True)
class DifferentialPricingResult:
    """Resolved physical commodity price with full ordered differential provenance."""

    benchmark_price: Decimal
    benchmark_unit: str
    physical_price: Decimal
    unrounded_physical_price: Decimal
    output_unit: str
    net_price_delta: Decimal | None
    applied: tuple[AppliedDifferential, ...]
    benchmark_id: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "benchmark_price", _decimal(self.benchmark_price, "benchmark_price"))
        object.__setattr__(self, "benchmark_unit", _text(self.benchmark_unit, "benchmark_unit"))
        object.__setattr__(self, "physical_price", _decimal(self.physical_price, "physical_price"))
        object.__setattr__(
            self,
            "unrounded_physical_price",
            _decimal(self.unrounded_physical_price, "unrounded_physical_price"),
        )
        object.__setattr__(self, "output_unit", _text(self.output_unit, "output_unit"))
        if self.net_price_delta is not None:
            object.__setattr__(
                self, "net_price_delta", _decimal(self.net_price_delta, "net_price_delta")
            )
        steps = tuple(self.applied)
        if not all(isinstance(step, AppliedDifferential) for step in steps):
            raise TypeError("applied must contain AppliedDifferential instances")
        object.__setattr__(self, "applied", steps)
        object.__setattr__(self, "benchmark_id", _opt_text(self.benchmark_id, "benchmark_id"))
        object.__setattr__(self, "metadata", _freeze(self.metadata))

    def category_totals(self) -> Mapping[DifferentialCategory, Decimal]:
        """Return net price delta per category when all steps share a single price unit."""
        if any(step.input_unit != self.benchmark_unit or step.output_unit != self.benchmark_unit for step in self.applied):
            raise ValueError(
                "Cannot aggregate category totals across steps with different price units"
            )
        totals: dict[DifferentialCategory, Decimal] = {}
        for step in self.applied:
            totals[step.category] = totals.get(step.category, Decimal(0)) + step.price_delta
        return MappingProxyType(totals)


def apply_differentials(
    benchmark_price: Decimal | int,
    *,
    benchmark_unit: str,
    differentials: Iterable[PriceDifferential],
    rounding_mode: RoundingMode | str | None = None,
    decimal_places: int | None = None,
    benchmark_id: str | None = None,
) -> DifferentialPricingResult:
    """Apply an ordered sequence of contractual :class:`PriceDifferential` items to a benchmark price."""
    base_price = _decimal(benchmark_price, "benchmark_price")
    base_unit = _text(benchmark_unit, "benchmark_unit")
    diff_tuple = tuple(differentials)
    if not all(isinstance(item, PriceDifferential) for item in diff_tuple):
        raise TypeError("differentials must contain PriceDifferential instances")

    current_price = base_price
    current_unit = base_unit
    applied_steps: list[AppliedDifferential] = []

    for diff in diff_tuple:
        mode = cast(DifferentialMode, diff.mode)
        if mode is DifferentialMode.ADDITIVE:
            if diff.unit != current_unit:
                raise ValueError(
                    f"Additive differential unit {diff.unit!r} does not match current price unit "
                    f"{current_unit!r}"
                )
            assert diff.value is not None
            next_price = current_price + diff.value
            next_unit = diff.output_unit if diff.output_unit is not None else current_unit
        elif mode is DifferentialMode.MULTIPLICATIVE:
            assert diff.value is not None
            next_price = current_price * diff.value
            next_unit = diff.output_unit if diff.output_unit is not None else current_unit
        elif mode is DifferentialMode.PERCENTAGE:
            assert diff.value is not None
            next_price = current_price * (Decimal(1) + diff.value)
            next_unit = diff.output_unit if diff.output_unit is not None else current_unit
        else:
            # DifferentialMode.CONTRACTUAL
            assert diff.calculator is not None
            next_price = _decimal(
                diff.calculator(current_price, diff.parameters),
                "contractual differential result",
            )
            next_unit = diff.output_unit if diff.output_unit is not None else current_unit

        applied_steps.append(
            AppliedDifferential(
                category=cast(DifferentialCategory, diff.category),
                mode=mode,
                unit=diff.unit,
                input_price=current_price,
                output_price=next_price,
                price_delta=next_price - current_price,
                input_unit=current_unit,
                output_unit=next_unit,
                name=diff.name,
                reference=diff.reference,
            )
        )
        current_price = next_price
        current_unit = next_unit

    final_price = _round_decimal(current_price, rounding_mode, decimal_places)
    net_delta = current_price - base_price if current_unit == base_unit else None

    return DifferentialPricingResult(
        benchmark_price=base_price,
        benchmark_unit=base_unit,
        physical_price=final_price,
        unrounded_physical_price=current_price,
        output_unit=current_unit,
        net_price_delta=net_delta,
        applied=tuple(applied_steps),
        benchmark_id=benchmark_id,
        metadata={
            "differential_count": len(applied_steps),
            "unit_changed": current_unit != base_unit,
        },
    )


def additive_physical_price(
    benchmark_price: Decimal | int,
    *,
    unit: str,
    location: Decimal | int = Decimal(0),
    quality: Decimal | int = Decimal(0),
    delivery: Decimal | int = Decimal(0),
    contract: Decimal | int = Decimal(0),
    rounding_mode: RoundingMode | str | None = None,
    decimal_places: int | None = None,
    benchmark_id: str | None = None,
) -> DifferentialPricingResult:
    """Compute ``P_physical = P_benchmark + D_location + D_quality + D_delivery + D_contract``."""
    diffs = (
        PriceDifferential.additive(DifferentialCategory.LOCATION, location, unit=unit, name="location"),
        PriceDifferential.additive(DifferentialCategory.QUALITY, quality, unit=unit, name="quality"),
        PriceDifferential.additive(DifferentialCategory.TIMING, delivery, unit=unit, name="delivery"),
        PriceDifferential.additive(DifferentialCategory.CUSTOM, contract, unit=unit, name="contract"),
    )
    return apply_differentials(
        benchmark_price,
        benchmark_unit=unit,
        differentials=diffs,
        rounding_mode=rounding_mode,
        decimal_places=decimal_places,
        benchmark_id=benchmark_id,
    )
