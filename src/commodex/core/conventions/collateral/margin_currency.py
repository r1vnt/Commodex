"""Collateral currency denomination and cross-currency FX conventions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from decimal import Decimal

__all__ = [
    "MarginCurrencyConvention",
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


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _exact_time(value: object, name: str) -> time:
    if type(value) is not time:
        raise TypeError(f"{name} must be an exact datetime.time")
    if value.tzinfo is not None:
        raise ValueError(f"{name} must be a naive wall-clock time; supply timezone separately")
    return value


@dataclass(frozen=True, slots=True)
class MarginCurrencyConvention:
    """Base and eligible collateral currency denominations and FX reference rules."""

    base_currency: str
    eligible_currencies: tuple[str, ...]
    fx_rate_source_reference: str | None = None
    fx_fixing_time: time | None = None
    fx_fixing_timezone: str | None = None
    cross_currency_haircut_applicable: bool = False
    default_cross_currency_haircut: Decimal = Decimal("0")
    notes: str = ""

    def __post_init__(self) -> None:
        base = _text(self.base_currency, "base_currency").upper()
        elig = tuple(dict.fromkeys(_text(c, "eligible_currencies[]").upper() for c in self.eligible_currencies))
        if not elig:
            raise ValueError("eligible_currencies must contain at least one currency")
        if self.fx_fixing_time is not None:
            _exact_time(self.fx_fixing_time, "fx_fixing_time")
        if type(self.cross_currency_haircut_applicable) is not bool:
            raise TypeError("cross_currency_haircut_applicable must be bool")
        fx_h = _decimal(self.default_cross_currency_haircut, "default_cross_currency_haircut")
        if fx_h < 0 or fx_h > Decimal("1"):
            raise ValueError("default_cross_currency_haircut must be in [0, 1]")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "base_currency", base)
        object.__setattr__(self, "eligible_currencies", elig)
        object.__setattr__(
            self,
            "fx_rate_source_reference",
            _opt_text(self.fx_rate_source_reference, "fx_rate_source_reference"),
        )
        object.__setattr__(
            self,
            "fx_fixing_timezone",
            _opt_text(self.fx_fixing_timezone, "fx_fixing_timezone"),
        )
        object.__setattr__(self, "default_cross_currency_haircut", fx_h)

    def is_eligible_currency(self, currency: str) -> bool:
        """Return True if ``currency`` is eligible under this convention."""
        return _text(currency, "currency").upper() in self.eligible_currencies

    def requires_fx_conversion(self, currency: str) -> bool:
        """Return True if posting in ``currency`` differs from ``base_currency``."""
        return _text(currency, "currency").upper() != self.base_currency
