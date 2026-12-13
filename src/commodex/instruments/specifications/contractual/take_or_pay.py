"""Take-or-pay and minimum annual quantity commercial term specifications."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ....core.conventions.contract import TakeOrPayRule, TakeOrPayShortfallTreatment
from ....core.units.registry import parse_unit
from ..identifiers import _text

__all__ = [
    "TakeOrPaySpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_decimal(value: object, name: str, *, allow_zero: bool = True) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise TypeError(f"{name} must be an exact Decimal or int, not {type(value).__name__}")
    dec = Decimal(value)
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    if dec < 0 or (not allow_zero and dec == 0):
        raise ValueError(f"{name} must be {'non-negative' if allow_zero else 'strictly positive'}")
    return dec


@dataclass(frozen=True, slots=True)
class TakeOrPaySpecification:
    """Declarative take-or-pay obligation (minimum quantity, shortfall treatment, exclusions)."""

    quantity_unit: str
    take_or_pay_percentage: Decimal | None = None
    minimum_annual_quantity: Decimal | None = None
    annual_contract_quantity: Decimal | None = None
    shortfall_treatment: TakeOrPayShortfallTreatment | str = TakeOrPayShortfallTreatment.COMBINED_PAYMENT_AND_MAKE_UP
    shortfall_price_percentage: Decimal = Decimal("1")
    force_majeure_reduces_minimum: bool = True
    seller_shortfall_reduces_minimum: bool = True
    planned_maintenance_reduces_minimum: bool = True
    core_rule: TakeOrPayRule | None = None
    convention_id: str | None = None

    def __post_init__(self) -> None:
        unit = _text(self.quantity_unit, "quantity_unit")
        parse_unit(unit)
        object.__setattr__(self, "quantity_unit", unit)

        pct = (
            _exact_decimal(self.take_or_pay_percentage, "take_or_pay_percentage", allow_zero=False)
            if self.take_or_pay_percentage is not None
            else None
        )
        if pct is not None and pct > 1:
            raise ValueError("take_or_pay_percentage must be in (0, 1]")
        maq = (
            _exact_decimal(self.minimum_annual_quantity, "minimum_annual_quantity", allow_zero=False)
            if self.minimum_annual_quantity is not None
            else None
        )
        acq = (
            _exact_decimal(self.annual_contract_quantity, "annual_contract_quantity", allow_zero=False)
            if self.annual_contract_quantity is not None
            else None
        )
        if pct is None and maq is None:
            raise ValueError(
                "TakeOrPaySpecification requires either take_or_pay_percentage or minimum_annual_quantity"
            )
        if maq is not None and acq is not None and maq > acq:
            raise ValueError("minimum_annual_quantity cannot exceed annual_contract_quantity")

        object.__setattr__(self, "take_or_pay_percentage", pct)
        object.__setattr__(self, "minimum_annual_quantity", maq)
        object.__setattr__(self, "annual_contract_quantity", acq)
        object.__setattr__(self, "shortfall_treatment", TakeOrPayShortfallTreatment(self.shortfall_treatment))
        sp = _exact_decimal(self.shortfall_price_percentage, "shortfall_price_percentage", allow_zero=False)
        if sp > 1:
            raise ValueError("shortfall_price_percentage must be in (0, 1]")
        object.__setattr__(self, "shortfall_price_percentage", sp)

        for flag in (
            "force_majeure_reduces_minimum",
            "seller_shortfall_reduces_minimum",
            "planned_maintenance_reduces_minimum",
        ):
            if type(getattr(self, flag)) is not bool:
                raise TypeError(f"{flag} must be bool")
        if self.core_rule is not None and not isinstance(self.core_rule, TakeOrPayRule):
            raise TypeError("core_rule must be a TakeOrPayRule")
        object.__setattr__(self, "convention_id", _opt_text(self.convention_id, "convention_id"))
