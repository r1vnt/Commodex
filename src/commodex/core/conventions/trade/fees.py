"""Trade fee basis, fee currency, and multi-currency fee schedule conventions."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .enums import FeeBasis, FeeCategory

__all__ = [
    "TradeFeeRule",
    "TradeFeeScheduleConvention",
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


@dataclass(frozen=True, slots=True)
class TradeFeeRule:
    """Single contractual trade, clearing, exchange, or brokerage fee specification."""

    fee_id: str
    category: FeeCategory
    basis: FeeBasis
    rate: Decimal
    currency: str
    payer: str | None = None
    recipient_id: str | None = None
    minimum_fee: Decimal | None = None
    maximum_fee: Decimal | None = None
    unit: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        rate = _decimal(self.rate, "rate")
        if rate < 0:
            raise ValueError("rate must be non-negative")
        min_f = _decimal(self.minimum_fee, "minimum_fee") if self.minimum_fee is not None else None
        max_f = _decimal(self.maximum_fee, "maximum_fee") if self.maximum_fee is not None else None
        if min_f is not None and min_f < 0:
            raise ValueError("minimum_fee must be non-negative")
        if max_f is not None and max_f < 0:
            raise ValueError("maximum_fee must be non-negative")
        if min_f is not None and max_f is not None and min_f > max_f:
            raise ValueError("minimum_fee must be <= maximum_fee")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "fee_id", _text(self.fee_id, "fee_id"))
        object.__setattr__(self, "category", FeeCategory(self.category))
        object.__setattr__(self, "basis", FeeBasis(self.basis))
        object.__setattr__(self, "rate", rate)
        object.__setattr__(self, "currency", _text(self.currency, "currency").upper())
        object.__setattr__(self, "payer", _opt_text(self.payer, "payer"))
        object.__setattr__(self, "recipient_id", _opt_text(self.recipient_id, "recipient_id"))
        object.__setattr__(self, "minimum_fee", min_f)
        object.__setattr__(self, "maximum_fee", max_f)
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))

    def calculate_fee(
        self,
        *,
        lots: Decimal | int | str | None = None,
        units: Decimal | int | str | None = None,
        notional: Decimal | int | str | None = None,
    ) -> Decimal:
        """Calculate exact ``Decimal`` fee amount in ``self.currency``."""
        if self.basis is FeeBasis.FIXED:
            amount = self.rate
        elif self.basis is FeeBasis.PER_LOT:
            if lots is None:
                raise ValueError("lots is required for PER_LOT fee calculation")
            amount = abs(_decimal(lots, "lots")) * self.rate
        elif self.basis is FeeBasis.PER_UNIT:
            if units is None:
                raise ValueError("units is required for PER_UNIT fee calculation")
            amount = abs(_decimal(units, "units")) * self.rate
        elif self.basis is FeeBasis.PERCENTAGE_OF_NOTIONAL:
            if notional is None:
                raise ValueError("notional is required for PERCENTAGE_OF_NOTIONAL fee calculation")
            amount = abs(_decimal(notional, "notional")) * self.rate
        else:
            raise ValueError(f"FeeBasis {self.basis.value!r} requires an external calculator")

        if self.minimum_fee is not None:
            amount = max(self.minimum_fee, amount)
        if self.maximum_fee is not None:
            amount = min(self.maximum_fee, amount)
        return amount


@dataclass(frozen=True, slots=True)
class TradeFeeScheduleConvention:
    """Schedule of trade fee rules preserving per-currency totals without implicit FX."""

    rules: tuple[TradeFeeRule, ...] = ()
    default_fee_currency: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        rules = tuple(self.rules)
        if any(not isinstance(r, TradeFeeRule) for r in rules):
            raise TypeError("rules must contain TradeFeeRule instances")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

        object.__setattr__(self, "rules", rules)
        ccy = _opt_text(self.default_fee_currency, "default_fee_currency")
        object.__setattr__(self, "default_fee_currency", ccy.upper() if ccy is not None else None)

    def fees_by_currency(
        self,
        *,
        lots: Decimal | int | str | None = None,
        units: Decimal | int | str | None = None,
        notional: Decimal | int | str | None = None,
    ) -> dict[str, Decimal]:
        """Aggregate fee amounts grouped strictly by payment currency."""
        totals: dict[str, Decimal] = {}
        for rule in self.rules:
            amt = rule.calculate_fee(lots=lots, units=units, notional=notional)
            totals[rule.currency] = totals.get(rule.currency, Decimal("0")) + amt
        return totals
