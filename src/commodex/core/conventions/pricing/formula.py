"""Contractual formula, tiered, cost-plus, and custom pricing rules."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from typing import TypeAlias, cast

from ...calendar.provenance import freeze_audit_value
from ..enums import RoundingMode
from ..settlement.rounding import round_decimal
from .enums import CostPlusMarginMode, TierPricingMode

__all__ = [
    "CostComponent",
    "CostPlusRule",
    "CustomPriceCalculator",
    "CustomPriceRule",
    "FormulaComponent",
    "LinearFormulaRule",
    "PriceTier",
    "TieredPriceRule",
    "evaluate_cost_plus_price",
    "evaluate_custom_price",
    "evaluate_linear_formula",
    "evaluate_tiered_price",
]

CustomPriceCalculator: TypeAlias = Callable[[Mapping[str, object]], Decimal]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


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


@dataclass(frozen=True, slots=True)
class FormulaComponent:
    """One linear input term ``coefficient * (input_value + offset)`` in a contractual formula."""

    input_name: str
    coefficient: Decimal
    offset: Decimal = Decimal(0)
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "input_name", _text(self.input_name, "input_name"))
        object.__setattr__(self, "coefficient", _decimal(self.coefficient, "coefficient"))
        object.__setattr__(self, "offset", _decimal(self.offset, "offset"))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")


@dataclass(frozen=True, slots=True)
class LinearFormulaRule:
    """Contractual linear combination ``constant + sum(a_k * (x_k + b_k))`` (e.g. LNG oil-indexation)."""

    components: Iterable[FormulaComponent]
    currency: str
    price_unit: str
    constant: Decimal = Decimal(0)
    rounding_mode: RoundingMode | str | None = None
    decimal_places: int | None = None

    def __post_init__(self) -> None:
        comps = tuple(self.components)
        if not comps:
            raise ValueError("LinearFormulaRule requires at least one FormulaComponent")
        if not all(isinstance(c, FormulaComponent) for c in comps):
            raise TypeError("components must contain FormulaComponent instances")
        object.__setattr__(self, "components", comps)
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _text(self.price_unit, "price_unit"))
        object.__setattr__(self, "constant", _decimal(self.constant, "constant"))
        if self.rounding_mode is not None:
            object.__setattr__(self, "rounding_mode", RoundingMode(self.rounding_mode))
        if self.decimal_places is not None:
            if (
                isinstance(self.decimal_places, bool)
                or not isinstance(self.decimal_places, int)
                or self.decimal_places < 0
            ):
                raise ValueError("decimal_places must be a non-negative integer")


def evaluate_linear_formula(
    rule: LinearFormulaRule,
    inputs: Mapping[str, Decimal | int],
) -> Decimal:
    """Evaluate a contractual :class:`LinearFormulaRule` against named input values."""
    if not isinstance(rule, LinearFormulaRule):
        raise TypeError("rule must be a LinearFormulaRule")
    if not isinstance(inputs, Mapping):
        raise TypeError("inputs must be a mapping of input names to Decimal/int values")
    total = rule.constant
    for comp in rule.components:
        if comp.input_name not in inputs:
            raise ValueError(f"Missing formula input {comp.input_name!r}")
        val = _decimal(inputs[comp.input_name], f"inputs[{comp.input_name!r}]")
        total += comp.coefficient * (val + comp.offset)
    if rule.decimal_places is not None:
        return round_decimal(
            total,
            mode=rule.rounding_mode or RoundingMode.HALF_UP,
            decimal_places=rule.decimal_places,
        )
    return total


@dataclass(frozen=True, slots=True)
class PriceTier:
    """One half-open quantity tier ``[lower_bound, upper_bound)`` with unit price."""

    lower_bound: Decimal
    upper_bound: Decimal | None
    unit_price: Decimal

    def __post_init__(self) -> None:
        lo = _decimal(self.lower_bound, "lower_bound", allow_negative=False)
        object.__setattr__(self, "lower_bound", lo)
        if self.upper_bound is not None:
            hi = _decimal(self.upper_bound, "upper_bound", allow_negative=False)
            if hi <= lo:
                raise ValueError("PriceTier upper_bound must exceed lower_bound")
            object.__setattr__(self, "upper_bound", hi)
        object.__setattr__(self, "unit_price", _decimal(self.unit_price, "unit_price"))


@dataclass(frozen=True, slots=True)
class TieredPriceRule:
    """Contiguous quantity-tiered pricing schedule starting at 0."""

    tiers: Iterable[PriceTier]
    quantity_unit: str
    currency: str
    price_unit: str
    mode: TierPricingMode | str = TierPricingMode.MARGINAL
    rounding_mode: RoundingMode | str | None = None
    decimal_places: int | None = None

    def __post_init__(self) -> None:
        tier_tuple = tuple(sorted(self.tiers, key=lambda t: t.lower_bound))
        if not tier_tuple:
            raise ValueError("TieredPriceRule requires at least one PriceTier")
        if not all(isinstance(t, PriceTier) for t in tier_tuple):
            raise TypeError("tiers must contain PriceTier instances")
        if tier_tuple[0].lower_bound != 0:
            raise ValueError("First PriceTier must start at lower_bound=0")
        for idx in range(len(tier_tuple) - 1):
            curr, nxt = tier_tuple[idx], tier_tuple[idx + 1]
            if curr.upper_bound is None:
                raise ValueError("Only the final PriceTier may have upper_bound=None")
            if curr.upper_bound != nxt.lower_bound:
                raise ValueError("PriceTiers must be contiguous without gaps or overlaps")
        object.__setattr__(self, "tiers", tier_tuple)
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _text(self.price_unit, "price_unit"))
        object.__setattr__(self, "mode", TierPricingMode(self.mode))
        if self.rounding_mode is not None:
            object.__setattr__(self, "rounding_mode", RoundingMode(self.rounding_mode))
        if self.decimal_places is not None:
            if (
                isinstance(self.decimal_places, bool)
                or not isinstance(self.decimal_places, int)
                or self.decimal_places < 0
            ):
                raise ValueError("decimal_places must be a non-negative integer")


def evaluate_tiered_price(
    rule: TieredPriceRule,
    quantity: Decimal | int,
) -> Decimal:
    """Return the effective unit price for ``quantity`` under marginal or all-in tiering."""
    if not isinstance(rule, TieredPriceRule):
        raise TypeError("rule must be a TieredPriceRule")
    qty = _decimal(quantity, "quantity", allow_negative=False, allow_zero=False)
    max_tier = rule.tiers[-1]
    if max_tier.upper_bound is not None and qty > max_tier.upper_bound:
        raise ValueError(
            f"Quantity {qty} exceeds highest tier upper_bound {max_tier.upper_bound}"
        )

    if rule.mode is TierPricingMode.ALL_IN_VOLUME:
        chosen = max_tier
        for tier in rule.tiers:
            if tier.lower_bound < qty and (tier.upper_bound is None or qty <= tier.upper_bound):
                chosen = tier
                break
        raw = chosen.unit_price
    else:
        # TierPricingMode.MARGINAL: exact blended unit price across filled blocks
        total_value = Fraction(0)
        for tier in rule.tiers:
            if qty <= tier.lower_bound:
                break
            hi = qty if tier.upper_bound is None else min(qty, tier.upper_bound)
            slice_qty = hi - tier.lower_bound
            total_value += Fraction(slice_qty) * Fraction(tier.unit_price)
        blended = total_value / Fraction(qty)
        raw = Decimal(blended.numerator) / Decimal(blended.denominator)

    if rule.decimal_places is not None:
        return round_decimal(
            raw,
            mode=rule.rounding_mode or RoundingMode.HALF_UP,
            decimal_places=rule.decimal_places,
        )
    return raw


@dataclass(frozen=True, slots=True)
class CostComponent:
    """One defined per-unit cost item in a cost-plus pricing arrangement."""

    name: str
    unit_cost: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _text(self.name, "name"))
        object.__setattr__(self, "unit_cost", _decimal(self.unit_cost, "unit_cost"))


@dataclass(frozen=True, slots=True)
class CostPlusRule:
    """Contractual cost-plus pricing specification (defined costs plus contractual margin)."""

    margin: Decimal
    currency: str
    price_unit: str
    margin_mode: CostPlusMarginMode | str = CostPlusMarginMode.ADDITIVE_PER_UNIT
    rounding_mode: RoundingMode | str | None = None
    decimal_places: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "margin", _decimal(self.margin, "margin"))
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _text(self.price_unit, "price_unit"))
        object.__setattr__(self, "margin_mode", CostPlusMarginMode(self.margin_mode))
        if self.rounding_mode is not None:
            object.__setattr__(self, "rounding_mode", RoundingMode(self.rounding_mode))
        if self.decimal_places is not None:
            if (
                isinstance(self.decimal_places, bool)
                or not isinstance(self.decimal_places, int)
                or self.decimal_places < 0
            ):
                raise ValueError("decimal_places must be a non-negative integer")


def evaluate_cost_plus_price(
    rule: CostPlusRule,
    cost_components: Iterable[CostComponent],
) -> Decimal:
    """Compute a contractual cost-plus unit price from defined cost components."""
    if not isinstance(rule, CostPlusRule):
        raise TypeError("rule must be a CostPlusRule")
    items = tuple(cost_components)
    if not items:
        raise ValueError("Cost-plus pricing requires at least one CostComponent")
    if not all(isinstance(item, CostComponent) for item in items):
        raise TypeError("cost_components must contain CostComponent instances")
    base_cost = sum((item.unit_cost for item in items), Decimal(0))
    if rule.margin_mode is CostPlusMarginMode.ADDITIVE_PER_UNIT:
        raw = base_cost + rule.margin
    else:
        raw = base_cost * (Decimal(1) + rule.margin)
    if rule.decimal_places is not None:
        return round_decimal(
            raw,
            mode=rule.rounding_mode or RoundingMode.HALF_UP,
            decimal_places=rule.decimal_places,
        )
    return raw


@dataclass(frozen=True, slots=True)
class CustomPriceRule:
    """User-defined contractual pricing formula."""

    calculator: CustomPriceCalculator
    currency: str
    price_unit: str
    label: str = "custom"
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not callable(self.calculator):
            raise TypeError("calculator must be callable")
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        object.__setattr__(self, "price_unit", _text(self.price_unit, "price_unit"))
        object.__setattr__(self, "label", _text(self.label, "label"))
        object.__setattr__(self, "parameters", _freeze(self.parameters))


def evaluate_custom_price(
    rule: CustomPriceRule,
    inputs: Mapping[str, object] | None = None,
) -> Decimal:
    """Evaluate a user-defined contractual :class:`CustomPriceRule`."""
    if not isinstance(rule, CustomPriceRule):
        raise TypeError("rule must be a CustomPriceRule")
    merged: dict[str, object] = dict(rule.parameters)
    if inputs is not None:
        if not isinstance(inputs, Mapping):
            raise TypeError("inputs must be a mapping")
        merged.update(inputs)
    return _decimal(rule.calculator(merged), "custom price result")
