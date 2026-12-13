"""Make-up rights specifications for deferred take-or-pay quantity entitlements."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.conventions.contract import MakeUpPricingBasis, MakeUpRightsRule
from ....core.units.registry import parse_unit
from ..identifiers import _text

__all__ = [
    "MakeUpRightsSpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be an exact Decimal or int, not {type(value).__name__}")
    dec = Decimal(value)
    if not dec.is_finite() or dec <= 0:
        raise ValueError(f"{name} must be strictly positive and finite")
    return dec


@dataclass(frozen=True, slots=True)
class MakeUpRightsSpecification:
    """Declarative make-up entitlement terms (recovery window, pricing basis, caps)."""

    recovery_window_years: int
    pricing_basis: MakeUpPricingBasis | str = MakeUpPricingBasis.PRICE_DIFFERENTIAL_TRUE_UP
    require_current_period_minimum_first: bool = True
    max_annual_recovery_percentage: Decimal | None = None
    max_annual_recovery_quantity: Decimal | None = None
    quantity_unit: str | None = None
    expires_at_contract_end: bool = True
    cash_refund_at_expiry: bool = False
    core_rule: MakeUpRightsRule | None = None
    convention_id: str | None = None

    def __post_init__(self) -> None:
        if isinstance(self.recovery_window_years, bool) or not isinstance(self.recovery_window_years, int):
            raise TypeError("recovery_window_years must be an integer")
        if self.recovery_window_years < 1:
            raise ValueError("recovery_window_years must be at least 1")
        object.__setattr__(self, "pricing_basis", MakeUpPricingBasis(self.pricing_basis))
        for flag in (
            "require_current_period_minimum_first",
            "expires_at_contract_end",
            "cash_refund_at_expiry",
        ):
            if type(getattr(self, flag)) is not bool:
                raise TypeError(f"{flag} must be bool")
        if self.max_annual_recovery_percentage is not None:
            pct = _exact_decimal(self.max_annual_recovery_percentage, "max_annual_recovery_percentage")
            if pct > 1:
                raise ValueError("max_annual_recovery_percentage must be in (0, 1]")
            object.__setattr__(self, "max_annual_recovery_percentage", pct)
        if self.max_annual_recovery_quantity is not None:
            object.__setattr__(
                self,
                "max_annual_recovery_quantity",
                _exact_decimal(self.max_annual_recovery_quantity, "max_annual_recovery_quantity"),
            )
        unit = _opt_text(self.quantity_unit, "quantity_unit")
        if unit is not None:
            parse_unit(unit)
        object.__setattr__(self, "quantity_unit", unit)
        if self.core_rule is not None and not isinstance(self.core_rule, MakeUpRightsRule):
            raise TypeError("core_rule must be a MakeUpRightsRule")
        object.__setattr__(self, "convention_id", _opt_text(self.convention_id, "convention_id"))
