"""Minimum transfer amount (MTA) and margin rounding conventions."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP

from .enums import CollateralPartyRole, MarginRoundingDirection

__all__ = [
    "MinimumTransferAmountConvention",
]


def _decimal(value: object, name: str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, (int, str)):
        result = Decimal(value)
    else:
        raise TypeError(f"{name} must be Decimal, int, or str (not {type(value).__name__})")
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


@dataclass(frozen=True, slots=True)
class MinimumTransferAmountConvention:
    """Minimum applicable collateral movement and margin-call rounding convention."""

    amount: Decimal
    currency: str
    rounding_increment: Decimal | None = None
    rounding_direction: MarginRoundingDirection = MarginRoundingDirection.UP
    applies_to_party: CollateralPartyRole = CollateralPartyRole.MUTUAL
    waive_mta_on_full_return: bool = True
    notes: str = ""

    def __post_init__(self) -> None:
        amt = _decimal(self.amount, "amount")
        if amt < 0:
            raise ValueError("amount must be non-negative")
        inc = (
            _decimal(self.rounding_increment, "rounding_increment")
            if self.rounding_increment is not None
            else None
        )
        if inc is not None and inc <= 0:
            raise ValueError("rounding_increment must be positive")
        if type(self.waive_mta_on_full_return) is not bool:
            raise TypeError("waive_mta_on_full_return must be bool")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "amount", amt)
        object.__setattr__(self, "currency", _text(self.currency, "currency").upper())
        object.__setattr__(self, "rounding_increment", inc)
        object.__setattr__(
            self, "rounding_direction", MarginRoundingDirection(self.rounding_direction)
        )
        object.__setattr__(self, "applies_to_party", CollateralPartyRole(self.applies_to_party))

    def requires_transfer(
        self,
        required_movement: Decimal | int | str,
        *,
        is_full_return: bool = False,
    ) -> bool:
        """Return True if ``required_movement`` meets or exceeds the MTA (or full-return waiver)."""
        mov = abs(_decimal(required_movement, "required_movement"))
        if mov == 0:
            return False
        if is_full_return and self.waive_mta_on_full_return:
            return True
        return mov >= self.amount

    def rounded_transfer_amount(
        self,
        required_movement: Decimal | int | str,
        *,
        is_full_return: bool = False,
    ) -> Decimal:
        """Apply MTA check and optional contractual rounding increment."""
        mov = _decimal(required_movement, "required_movement")
        if mov < 0:
            raise ValueError("required_movement must be non-negative")
        if not self.requires_transfer(mov, is_full_return=is_full_return):
            return Decimal("0")
        if self.rounding_increment is None:
            return mov

        inc = self.rounding_increment
        ratio = mov / inc
        if self.rounding_direction in (
            MarginRoundingDirection.UP,
            MarginRoundingDirection.TOWARD_SECURED_PARTY,
        ):
            steps = ratio.to_integral_value(rounding=ROUND_CEILING)
        elif self.rounding_direction in (
            MarginRoundingDirection.DOWN,
            MarginRoundingDirection.TOWARD_POSTER,
        ):
            steps = ratio.to_integral_value(rounding=ROUND_FLOOR)
        else:
            steps = ratio.to_integral_value(rounding=ROUND_HALF_UP)
        return steps * inc
