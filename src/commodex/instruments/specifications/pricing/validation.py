"""Validation rules for declarative instrument pricing specifications."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ....core.units.registry import parse_unit
from .averaging import AveragePriceSpecification
from .differential import DifferentialPriceSpecification
from .enums import PriceLimitKind, PricingMethod, PricingSpecificationScope
from .escalation import EscalationSpecification
from .fallback import PricingFallbackSpecification
from .fixed import FixedPriceSpecification
from .floating import FloatingPriceSpecification
from .formula import CustomPriceSpecification, FormulaPriceSpecification
from .index_linked import IndexLinkedPriceSpecification
from .price_optionalities import PriceOptionalitySpecification, TieredPriceSpecification
from .pricing_period import PricingPeriodSpecification
from .provisional import ProvisionalPriceSpecification

if TYPE_CHECKING:
    from .types import PricingSpecification

__all__ = [
    "validate_pricing_specification",
]


def _check_currency_alignment(spec_ccy: str | None, child_ccy: str | None, label: str) -> None:
    if spec_ccy is not None and child_ccy is not None and spec_ccy != child_ccy:
        raise ValueError(
            f"{label} currency ({child_ccy!r}) conflicts with PricingSpecification currency ({spec_ccy!r})"
        )


def _check_unit_alignment(spec_unit: str | None, child_unit: str | None, label: str) -> None:
    if spec_unit is not None and child_unit is not None and spec_unit != child_unit:
        raise ValueError(
            f"{label} quotation_unit ({child_unit!r}) conflicts with PricingSpecification quotation_unit ({spec_unit!r})"
        )


def validate_pricing_specification(spec: PricingSpecification) -> None:
    """Validate internal structural, scope, currency, unit, and method consistency."""
    for value, kind in (
        (spec.fixed, FixedPriceSpecification),
        (spec.floating, FloatingPriceSpecification),
        (spec.average, AveragePriceSpecification),
        (spec.differential, DifferentialPriceSpecification),
        (spec.formula, FormulaPriceSpecification),
        (spec.index_linked, IndexLinkedPriceSpecification),
        (spec.tiered, TieredPriceSpecification),
        (spec.escalation, EscalationSpecification),
        (spec.provisional, ProvisionalPriceSpecification),
        (spec.optionality, PriceOptionalitySpecification),
        (spec.custom, CustomPriceSpecification),
        (spec.pricing_period, PricingPeriodSpecification),
        (spec.fallback, PricingFallbackSpecification),
    ):
        if value is not None and not isinstance(value, kind):
            raise TypeError(f"Expected {kind.__name__}, got {type(value).__name__}")

    if spec.quotation_unit is not None:
        parse_unit(spec.quotation_unit)

    if spec.rounding_decimals is not None:
        if isinstance(spec.rounding_decimals, bool) or not isinstance(spec.rounding_decimals, int):
            raise TypeError("rounding_decimals must be an integer")
        if spec.rounding_decimals < 0:
            raise ValueError("rounding_decimals cannot be negative")

    method = spec.pricing_method
    scope = spec.scope

    # Method-to-component consistency
    required_by_method: dict[PricingMethod, tuple[str, object]] = {
        PricingMethod.FIXED_PRICE: ("fixed", spec.fixed),
        PricingMethod.FLOATING_PRICE: ("floating", spec.floating),
        PricingMethod.AVERAGE_PRICE: ("average", spec.average),
        PricingMethod.BENCHMARK_PLUS_DIFFERENTIAL: ("differential", spec.differential),
        PricingMethod.FORMULA_PRICE: ("formula", spec.formula),
        PricingMethod.INDEX_LINKED_PRICE: ("index_linked", spec.index_linked),
        PricingMethod.LAGGED_INDEX_PRICE: ("index_linked", spec.index_linked),
        PricingMethod.TIERED_PRICE: ("tiered", spec.tiered),
        PricingMethod.ESCALATING_PRICE: ("escalation", spec.escalation),
        PricingMethod.PROVISIONAL_PRICE: ("provisional", spec.provisional),
        PricingMethod.CAPPED_PRICE: ("optionality", spec.optionality),
        PricingMethod.FLOORED_PRICE: ("optionality", spec.optionality),
        PricingMethod.COLLARED_PRICE: ("optionality", spec.optionality),
        PricingMethod.CUSTOM_PRICE: ("custom", spec.custom),
    }
    if method in required_by_method:
        attr_name, attr_val = required_by_method[method]
        if attr_val is None:
            raise ValueError(f"pricing_method={method.value!r} requires {attr_name!r} to be populated")

    if method is PricingMethod.LAGGED_INDEX_PRICE and spec.index_linked is not None:
        if not spec.index_linked.is_lagged:
            raise ValueError("pricing_method='lagged_index_price' requires index_linked.lag_periods > 0")

    if method is PricingMethod.CAPPED_PRICE and spec.optionality is not None:
        if spec.optionality.kind is not PriceLimitKind.CAP:
            raise ValueError("pricing_method='capped_price' requires optionality.kind='cap'")
    elif method is PricingMethod.FLOORED_PRICE and spec.optionality is not None:
        if spec.optionality.kind is not PriceLimitKind.FLOOR:
            raise ValueError("pricing_method='floored_price' requires optionality.kind='floor'")
    elif method is PricingMethod.COLLARED_PRICE and spec.optionality is not None:
        if spec.optionality.kind is not PriceLimitKind.COLLAR:
            raise ValueError("pricing_method='collared_price' requires optionality.kind='collar'")

    # Product vs. trade scope consistency for fixed pricing
    if spec.fixed is not None:
        if scope is PricingSpecificationScope.PRODUCT and spec.fixed.amount is not None:
            raise ValueError(
                "Product-level PricingSpecification cannot embed a trade-specific fixed price amount"
            )
        if spec.fixed.scope is not scope:
            raise ValueError(
                f"fixed.scope ({spec.fixed.scope.value!r}) conflicts with PricingSpecification.scope ({scope.value!r})"
            )
        _check_currency_alignment(spec.currency, spec.fixed.currency, "fixed")
        _check_unit_alignment(spec.quotation_unit, spec.fixed.quotation_unit, "fixed")

    # Currency & quotation-unit consistency across sub-components
    for label, sub in (
        ("floating", spec.floating),
        ("average", spec.average),
        ("differential", spec.differential),
        ("formula", spec.formula),
        ("index_linked", spec.index_linked),
        ("tiered", spec.tiered),
        ("custom", spec.custom),
    ):
        if sub is not None:
            _check_currency_alignment(spec.currency, sub.currency, label)
            _check_unit_alignment(spec.quotation_unit, sub.quotation_unit, label)

    if spec.optionality is not None:
        cap = spec.optionality.cap or (spec.optionality.collar.cap if spec.optionality.collar else None)
        flr = spec.optionality.floor or (spec.optionality.collar.floor if spec.optionality.collar else None)
        if cap is not None:
            _check_currency_alignment(spec.currency, cap.currency, "optionality.cap")
            _check_unit_alignment(spec.quotation_unit, cap.quotation_unit, "optionality.cap")
            if not spec.allow_negative_prices and cap.cap_price is not None and cap.cap_price < 0:
                raise ValueError("Negative cap_price violates allow_negative_prices=False")
        if flr is not None:
            _check_currency_alignment(spec.currency, flr.currency, "optionality.floor")
            _check_unit_alignment(spec.quotation_unit, flr.quotation_unit, "optionality.floor")
            if not spec.allow_negative_prices and flr.floor_price is not None and flr.floor_price < 0:
                raise ValueError("Negative floor_price violates allow_negative_prices=False")
