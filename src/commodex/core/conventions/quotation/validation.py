"""Technical and commercial validation for quotation and spread conventions."""

from __future__ import annotations

from decimal import Decimal
from typing import cast

from .enums import NegativePricePolicy, QuotationStyle, SpreadQuotationMode
from .negative_prices import validate_price_bounds
from .spreads import SpreadQuotationConvention
from .types import QuotationConvention

__all__ = [
    "QuotationValidationError",
    "validate_quotation_convention",
    "validate_quoted_price",
    "validate_spread_convention",
]

_CURRENCY_STYLES = frozenset(
    {
        QuotationStyle.CURRENCY_PER_UNIT,
        QuotationStyle.CURRENCY_PER_TIME,
        QuotationStyle.CURRENCY_PER_LOT,
        QuotationStyle.CAPACITY_CHARGE,
        QuotationStyle.BENCHMARK_DIFFERENTIAL,
    }
)


class QuotationValidationError(ValueError):
    """Structured validation error for quotation or spread conventions."""

    def __init__(self, category: str, message: str):
        self.category = category
        super().__init__(f"{category}: {message}")


def validate_quotation_convention(
    convention: QuotationConvention,
    *,
    verify_pint_unit: bool = True,
) -> None:
    """Validate structural, scale, tick, bounds, and Units consistency on a quotation convention."""
    if not isinstance(convention, QuotationConvention):
        raise QuotationValidationError("structural", "Expected a QuotationConvention")

    style = cast(QuotationStyle, convention.style)
    if style in _CURRENCY_STYLES:
        if convention.quotation_currency is None or convention.major_currency is None:
            raise QuotationValidationError(
                "currency",
                f"Quotation style {style.value!r} requires quotation_currency and major_currency",
            )

    scale = convention.price_scale
    if scale.is_minor_unit and scale.quote_currency is not None:
        if scale.quote_currency == scale.major_currency:
            raise QuotationValidationError(
                "scale",
                "Minor-unit price scale must distinguish quote_currency from major_currency",
            )

    if convention.price_bounds.policy is NegativePricePolicy.PROHIBITED:
        if style is QuotationStyle.BENCHMARK_DIFFERENTIAL:
            raise QuotationValidationError(
                "bounds",
                "Benchmark differentials can be positive or negative and should not prohibit negative prices",
            )

    if verify_pint_unit and convention.pint_unit_expression is not None:
        from pint.errors import PintError

        from ...units.registry import parse_unit

        try:
            parse_unit(convention.pint_unit_expression)
        except (PintError, ValueError, TypeError, SyntaxError, ArithmeticError) as exc:
            raise QuotationValidationError(
                "dimensional",
                f"Invalid pint_unit_expression {convention.pint_unit_expression!r}: {exc}",
            ) from exc

        if scale.pint_quote_unit is not None and scale.pint_major_unit is not None:
            from ...units import Q_

            try:
                Q_(1, scale.pint_quote_unit).to(scale.pint_major_unit)
            except (PintError, ValueError, TypeError) as exc:
                raise QuotationValidationError(
                    "dimensional",
                    f"pint_quote_unit {scale.pint_quote_unit!r} cannot convert to "
                    f"pint_major_unit {scale.pint_major_unit!r}: {exc}",
                ) from exc


def validate_quoted_price(
    price: Decimal | int,
    convention: QuotationConvention,
    *,
    check_tick: bool = True,
    check_bounds: bool = True,
) -> None:
    """Validate a quoted market price against ``convention`` bounds and tick increments."""
    if not isinstance(convention, QuotationConvention):
        raise QuotationValidationError("structural", "Expected a QuotationConvention")
    try:
        if check_bounds:
            validate_price_bounds(price, convention.price_bounds)
    except (TypeError, ValueError) as exc:
        raise QuotationValidationError("bounds", str(exc)) from exc
    if check_tick:
        try:
            valid = convention.tick_size_rule.is_valid_tick(price)
        except (TypeError, ValueError) as exc:
            raise QuotationValidationError("tick", str(exc)) from exc
        if not valid:
            tick = convention.tick_size_rule.increment_for(price)
            raise QuotationValidationError(
                "tick",
                f"Price {price} is not aligned with minimum increment {tick}",
            )


def validate_spread_convention(spread: SpreadQuotationConvention) -> None:
    """Validate leg signs, mode consistency, and unit relationships on a spread convention."""
    if not isinstance(spread, SpreadQuotationConvention):
        raise QuotationValidationError("structural", "Expected a SpreadQuotationConvention")
    if spread.quotation_mode is SpreadQuotationMode.RATIO:
        if len(spread.long_legs) != 1 or len(spread.short_legs) != 1:
            raise QuotationValidationError(
                "spread",
                "RATIO spread requires exactly one numerator (+1) leg and one denominator (-1) leg",
            )
