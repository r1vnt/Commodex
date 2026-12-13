"""Technical and structural validation for contractual pricing conventions."""

from __future__ import annotations

from typing import cast

from .enums import PriceLimitKind, PricingMethod
from .types import PricingConvention

__all__ = [
    "PricingValidationError",
    "validate_pricing_convention",
]


class PricingValidationError(ValueError):
    """Structured validation error for a contractual pricing convention."""

    def __init__(self, category: str, message: str):
        self.category = category
        super().__init__(f"{category}: {message}")


def validate_pricing_convention(convention: PricingConvention) -> None:
    """Validate that ``convention`` has consistent sub-rules for its declared :class:`PricingMethod`."""
    if not isinstance(convention, PricingConvention):
        raise PricingValidationError("structural", "Expected a PricingConvention")

    method = cast(PricingMethod, convention.method)

    required_by_method: dict[PricingMethod, str] = {
        PricingMethod.FIXED_PRICE: "fixed_rule",
        PricingMethod.FLOATING_PRICE: "floating_rule",
        PricingMethod.INDEX_LINKED_PRICE: "floating_rule",
        PricingMethod.LAGGED_INDEX_PRICE: "floating_rule",
        PricingMethod.BENCHMARK_PLUS_DIFFERENTIAL: "differential_rule",
        PricingMethod.AVERAGE_PRICE: "averaging_rule",
        PricingMethod.FORMULA_PRICE: "formula_rule",
        PricingMethod.ESCALATING_PRICE: "escalation_rule",
        PricingMethod.PROVISIONAL_PRICE: "provisional_rule",
        PricingMethod.TIERED_PRICE: "tiered_rule",
        PricingMethod.CAPPED_PRICE: "limit_rule",
        PricingMethod.FLOORED_PRICE: "limit_rule",
        PricingMethod.COLLARED_PRICE: "limit_rule",
        PricingMethod.COST_PLUS_PRICE: "cost_plus_rule",
        PricingMethod.CUSTOM_PRICE: "custom_rule",
    }

    req_attr = required_by_method[method]
    if getattr(convention, req_attr) is None:
        raise PricingValidationError(
            "structural", f"PricingMethod {method.value!r} requires {req_attr}"
        )

    if method is PricingMethod.LAGGED_INDEX_PRICE:
        has_lag = (
            (convention.floating_rule is not None and convention.floating_rule.lag_periods > 0)
            or (convention.window_rule is not None and convention.window_rule.lag_periods > 0)
        )
        if not has_lag:
            raise PricingValidationError(
                "contractual",
                "LAGGED_INDEX_PRICE requires lag_periods > 0 on floating_rule or window_rule",
            )

    if method is PricingMethod.CAPPED_PRICE and convention.limit_rule is not None:
        if convention.limit_rule.kind is not PriceLimitKind.CAP:
            raise PricingValidationError("contractual", "CAPPED_PRICE requires limit_rule.kind='cap'")
    if method is PricingMethod.FLOORED_PRICE and convention.limit_rule is not None:
        if convention.limit_rule.kind is not PriceLimitKind.FLOOR:
            raise PricingValidationError(
                "contractual", "FLOORED_PRICE requires limit_rule.kind='floor'"
            )
    if method is PricingMethod.COLLARED_PRICE and convention.limit_rule is not None:
        if convention.limit_rule.kind is not PriceLimitKind.COLLAR:
            raise PricingValidationError(
                "contractual", "COLLARED_PRICE requires limit_rule.kind='collar'"
            )

    # Currency consistency checks across sub-rules that declare a currency
    for attr in (
        "fixed_rule",
        "floating_rule",
        "formula_rule",
        "escalation_rule",
        "tiered_rule",
        "cost_plus_rule",
        "custom_rule",
    ):
        sub = getattr(convention, attr)
        if sub is not None and sub.currency != convention.currency:
            raise PricingValidationError(
                "currency",
                f"{attr}.currency {sub.currency!r} does not match convention.currency "
                f"{convention.currency!r}",
            )
