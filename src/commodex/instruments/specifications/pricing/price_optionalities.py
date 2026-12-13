"""Capped, floored, collared, and quantity-tiered contractual price optionalities."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.units.registry import parse_unit
from ..identifiers import _text
from .enums import PriceLimitKind, PricingMethod, PricingSpecificationScope, TierPricingMode

__all__ = [
    "PriceCapSpecification",
    "PriceCollarSpecification",
    "PriceFloorSpecification",
    "PriceOptionalitySpecification",
    "QuantityTierTerm",
    "TieredPriceSpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be an exact Decimal or int, not {type(value).__name__}")
    dec = Decimal(value)
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


@dataclass(frozen=True, slots=True)
class PriceCapSpecification:
    """Contractual price ceiling specification."""

    cap_price: Decimal | None = None
    cap_reference_id: str | None = None
    currency: str | None = None
    quotation_unit: str | None = None
    scope: PricingSpecificationScope | str = PricingSpecificationScope.TRADE

    def __post_init__(self) -> None:
        scope = PricingSpecificationScope(self.scope)
        object.__setattr__(self, "scope", scope)
        cap = _exact_decimal(self.cap_price, "cap_price") if self.cap_price is not None else None
        ref = _opt_text(self.cap_reference_id, "cap_reference_id")
        if scope is PricingSpecificationScope.TRADE and cap is None and ref is None:
            raise ValueError("Trade-level PriceCapSpecification requires cap_price or cap_reference_id")
        object.__setattr__(self, "cap_price", cap)
        object.__setattr__(self, "cap_reference_id", ref)
        ccy = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy.upper() if ccy is not None else None)
        unit = _opt_text(self.quotation_unit, "quotation_unit")
        if unit is not None:
            parse_unit(unit)
        object.__setattr__(self, "quotation_unit", unit)


@dataclass(frozen=True, slots=True)
class PriceFloorSpecification:
    """Contractual price floor specification."""

    floor_price: Decimal | None = None
    floor_reference_id: str | None = None
    currency: str | None = None
    quotation_unit: str | None = None
    scope: PricingSpecificationScope | str = PricingSpecificationScope.TRADE

    def __post_init__(self) -> None:
        scope = PricingSpecificationScope(self.scope)
        object.__setattr__(self, "scope", scope)
        flr = _exact_decimal(self.floor_price, "floor_price") if self.floor_price is not None else None
        ref = _opt_text(self.floor_reference_id, "floor_reference_id")
        if scope is PricingSpecificationScope.TRADE and flr is None and ref is None:
            raise ValueError("Trade-level PriceFloorSpecification requires floor_price or floor_reference_id")
        object.__setattr__(self, "floor_price", flr)
        object.__setattr__(self, "floor_reference_id", ref)
        ccy = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy.upper() if ccy is not None else None)
        unit = _opt_text(self.quotation_unit, "quotation_unit")
        if unit is not None:
            parse_unit(unit)
        object.__setattr__(self, "quotation_unit", unit)


@dataclass(frozen=True, slots=True)
class PriceCollarSpecification:
    """Contractual price collar combining both floor and cap bounds."""

    floor: PriceFloorSpecification
    cap: PriceCapSpecification

    def __post_init__(self) -> None:
        if not isinstance(self.floor, PriceFloorSpecification):
            raise TypeError("floor must be a PriceFloorSpecification")
        if not isinstance(self.cap, PriceCapSpecification):
            raise TypeError("cap must be a PriceCapSpecification")
        if (
            self.floor.floor_price is not None
            and self.cap.cap_price is not None
            and self.floor.floor_price > self.cap.cap_price
        ):
            raise ValueError("Price collar floor_price cannot exceed cap_price")
        if (
            self.floor.currency is not None
            and self.cap.currency is not None
            and self.floor.currency != self.cap.currency
        ):
            raise ValueError("Price collar floor and cap currencies must match")
        if (
            self.floor.quotation_unit is not None
            and self.cap.quotation_unit is not None
            and self.floor.quotation_unit != self.cap.quotation_unit
        ):
            raise ValueError("Price collar floor and cap quotation_units must match")


@dataclass(frozen=True, slots=True)
class PriceOptionalitySpecification:
    """Unified cap, floor, or collar contractual price-limit specification."""

    kind: PriceLimitKind | str
    cap: PriceCapSpecification | None = None
    floor: PriceFloorSpecification | None = None
    collar: PriceCollarSpecification | None = None
    underlying_method: PricingMethod | str | None = None

    def __post_init__(self) -> None:
        kind = PriceLimitKind(self.kind)
        object.__setattr__(self, "kind", kind)
        if self.cap is not None and not isinstance(self.cap, PriceCapSpecification):
            raise TypeError("cap must be a PriceCapSpecification")
        if self.floor is not None and not isinstance(self.floor, PriceFloorSpecification):
            raise TypeError("floor must be a PriceFloorSpecification")
        if self.collar is not None and not isinstance(self.collar, PriceCollarSpecification):
            raise TypeError("collar must be a PriceCollarSpecification")
        if self.underlying_method is not None:
            object.__setattr__(self, "underlying_method", PricingMethod(self.underlying_method))

        if kind is PriceLimitKind.CAP:
            if self.cap is None or self.floor is not None or self.collar is not None:
                raise ValueError("CAP optionality requires only cap")
        elif kind is PriceLimitKind.FLOOR:
            if self.floor is None or self.cap is not None or self.collar is not None:
                raise ValueError("FLOOR optionality requires only floor")
        elif kind is PriceLimitKind.COLLAR:
            if self.collar is not None:
                if self.cap is not None or self.floor is not None:
                    raise ValueError("Specify either collar or (floor and cap), not both")
            elif self.floor is not None and self.cap is not None:
                object.__setattr__(
                    self,
                    "collar",
                    PriceCollarSpecification(floor=self.floor, cap=self.cap),
                )
            else:
                raise ValueError("COLLAR optionality requires both floor and cap (or collar)")


@dataclass(frozen=True, slots=True)
class QuantityTierTerm:
    """Single quantity band and its applicable contractual pricing term."""

    min_quantity: Decimal
    max_quantity: Decimal | None = None
    unit_price: Decimal | None = None
    differential: Decimal | None = None
    benchmark_id: str | None = None
    formula_id: str | None = None
    tier_label: str | None = None

    def __post_init__(self) -> None:
        q_min = _exact_decimal(self.min_quantity, "min_quantity")
        if q_min < 0:
            raise ValueError("min_quantity cannot be negative")
        q_max = _exact_decimal(self.max_quantity, "max_quantity") if self.max_quantity is not None else None
        if q_max is not None and q_max <= q_min:
            raise ValueError("max_quantity must be strictly greater than min_quantity")
        up = _exact_decimal(self.unit_price, "unit_price") if self.unit_price is not None else None
        diff = _exact_decimal(self.differential, "differential") if self.differential is not None else None
        bmk = _opt_text(self.benchmark_id, "benchmark_id")
        fid = _opt_text(self.formula_id, "formula_id")
        if up is None and diff is None and bmk is None and fid is None:
            raise ValueError(
                "QuantityTierTerm requires at least one pricing term (unit_price, differential, benchmark_id, or formula_id)"
            )
        object.__setattr__(self, "min_quantity", q_min)
        object.__setattr__(self, "max_quantity", q_max)
        object.__setattr__(self, "unit_price", up)
        object.__setattr__(self, "differential", diff)
        object.__setattr__(self, "benchmark_id", bmk)
        object.__setattr__(self, "formula_id", fid)
        object.__setattr__(self, "tier_label", _opt_text(self.tier_label, "tier_label"))


@dataclass(frozen=True, slots=True)
class TieredPriceSpecification:
    """Declarative quantity-tiered pricing specification with contiguous non-overlapping bands."""

    quantity_unit: str
    tiers: tuple[QuantityTierTerm, ...]
    mode: TierPricingMode | str = TierPricingMode.MARGINAL
    currency: str | None = None
    quotation_unit: str | None = None

    def __post_init__(self) -> None:
        q_unit = _text(self.quantity_unit, "quantity_unit")
        parse_unit(q_unit)
        object.__setattr__(self, "quantity_unit", q_unit)
        items = tuple(self.tiers)
        if not items:
            raise ValueError("TieredPriceSpecification requires at least one tier")
        if any(not isinstance(t, QuantityTierTerm) for t in items):
            raise TypeError("tiers must contain QuantityTierTerm instances")
        ordered = tuple(sorted(items, key=lambda t: t.min_quantity))
        for prev, nxt in zip(ordered, ordered[1:]):
            if prev.max_quantity is None:
                raise ValueError("Only the highest quantity tier may have max_quantity=None")
            if nxt.min_quantity < prev.max_quantity:
                raise ValueError("Quantity tiers cannot overlap")
        object.__setattr__(self, "tiers", ordered)
        object.__setattr__(self, "mode", TierPricingMode(self.mode))
        ccy = _opt_text(self.currency, "currency")
        object.__setattr__(self, "currency", ccy.upper() if ccy is not None else None)
        p_unit = _opt_text(self.quotation_unit, "quotation_unit")
        if p_unit is not None:
            parse_unit(p_unit)
        object.__setattr__(self, "quotation_unit", p_unit)
