"""Validation for commercial commodity quantity conventions."""

from __future__ import annotations

from fractions import Fraction

from .types import QuantityConvention

__all__ = [
    "QuantityValidationError",
    "validate_quantity_convention",
]


class QuantityValidationError(ValueError):
    """Structured validation error for commercial quantity conventions."""

    def __init__(self, category: str, message: str):
        self.category = category
        super().__init__(f"{category}: {message}")


def validate_quantity_convention(convention: QuantityConvention) -> None:
    """Validate unit consistency and commercial constraints across a :class:`QuantityConvention`."""
    if not isinstance(convention, QuantityConvention):
        raise QuantityValidationError("structural", "Expected a QuantityConvention")

    unit = convention.quantity_unit
    if convention.measurement_basis.quantity_unit != unit:
        raise QuantityValidationError(
            "unit",
            f"measurement_basis.quantity_unit {convention.measurement_basis.quantity_unit!r} "
            f"does not match convention.quantity_unit {unit!r}",
        )

    for attr in (
        "lot_size_rule",
        "multiplier_rule",
        "minimum_quantity_rule",
        "tolerance_rule",
        "partial_quantity_rule",
        "transit_loss_rule",
        "rounding_rule",
    ):
        sub = getattr(convention, attr)
        if sub is not None and sub.quantity_unit is not None and sub.quantity_unit != unit:
            raise QuantityValidationError(
                "unit",
                f"{attr}.quantity_unit {sub.quantity_unit!r} does not match "
                f"convention.quantity_unit {unit!r}",
            )

    if convention.lot_size_rule is not None and convention.minimum_quantity_rule is not None:
        if not convention.lot_size_rule.allow_fractional_lots:
            ratio = Fraction(convention.minimum_quantity_rule.minimum_trade_quantity) / Fraction(
                convention.lot_size_rule.lot_size
            )
            if ratio.denominator != 1:
                raise QuantityValidationError(
                    "lot_size",
                    "minimum_trade_quantity must be a whole multiple of lot_size when "
                    "allow_fractional_lots=False",
                )
