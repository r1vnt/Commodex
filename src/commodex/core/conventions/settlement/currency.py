"""FX settlement and currency conversion conventions backed by ``commodex.core.units``."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...units.conversions import convert
from ...units.registry import Q_
from .rounding import StageRoundingRule
from .types import SettlementCurrencyRule

__all__ = [
    "FxConversionResult",
    "FxSettlementConvention",
    "convert_settlement_currency",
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


def _currency(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip().upper()
    if len(cleaned) != 3 or not cleaned.isalpha():
        raise ValueError(f"{name} must be a 3-letter ISO currency code, got {value!r}")
    return cleaned


@dataclass(frozen=True, slots=True)
class FxConversionResult:
    """Auditable monetary FX settlement conversion result."""

    source_amount: Decimal
    source_currency: str
    target_amount: Decimal
    target_currency: str
    applied_rate: Decimal
    fx_reference: str | None = None

    def to_units_quantity(self) -> Any:
        """Return the converted target amount as a currency-typed ``commodex.core.units`` Quantity."""
        return Q_(self.target_amount, self.target_currency)


@dataclass(frozen=True, slots=True)
class FxSettlementConvention:
    """Contractual FX settlement convention linking ``SettlementCurrencyRule`` with ``units``."""

    currency_rule: SettlementCurrencyRule
    fx_rounding: StageRoundingRule | None = None
    amount_rounding: StageRoundingRule | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.currency_rule, SettlementCurrencyRule):
            raise TypeError("currency_rule must be a SettlementCurrencyRule")
        if self.fx_rounding is not None and not isinstance(self.fx_rounding, StageRoundingRule):
            raise TypeError("fx_rounding must be a StageRoundingRule")
        if self.amount_rounding is not None and not isinstance(
            self.amount_rounding, StageRoundingRule
        ):
            raise TypeError("amount_rounding must be a StageRoundingRule")
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")

    def convert_amount(
        self,
        amount: Decimal | int | str,
        source_currency: str,
        *,
        fx_rates: Mapping[tuple[str, str] | str, Decimal | int | str] | None = None,
    ) -> FxConversionResult:
        """Convert ``amount`` from ``source_currency`` to ``currency_rule.settlement_currency``."""
        return convert_settlement_currency(
            amount,
            source_currency,
            self.currency_rule.settlement_currency,
            fx_rates=fx_rates,
            fx_reference=self.currency_rule.fx_benchmark_id,
            fx_rounding=self.fx_rounding,
            amount_rounding=self.amount_rounding,
        )


def convert_settlement_currency(
    amount: Decimal | int | str,
    source_currency: str,
    target_currency: str,
    *,
    fx_rates: Mapping[tuple[str, str] | str, Decimal | int | str] | None = None,
    fx_reference: str | None = None,
    fx_rounding: StageRoundingRule | None = None,
    amount_rounding: StageRoundingRule | None = None,
) -> FxConversionResult:
    """Convert a monetary settlement amount via ``commodex.core.units.convert``."""
    amt = _decimal(amount, "amount")
    src_ccy = _currency(source_currency, "source_currency")
    dst_ccy = _currency(target_currency, "target_currency")

    if src_ccy == dst_ccy:
        out = amount_rounding.apply(amt) if amount_rounding is not None else amt
        return FxConversionResult(
            source_amount=amt,
            source_currency=src_ccy,
            target_amount=out,
            target_currency=dst_ccy,
            applied_rate=Decimal("1"),
            fx_reference=fx_reference,
        )

    if not fx_rates:
        raise ValueError(
            f"Explicit fx_rates are required to convert settlement amount from {src_ccy} to {dst_ccy}"
        )

    normalized_rates: dict[tuple[str, str] | str, Decimal] = {}
    for pair, raw_rate in fx_rates.items():
        rate_dec = _decimal(raw_rate, f"fx_rates[{pair!r}]")
        if rate_dec <= 0:
            raise ValueError(f"FX rate for {pair!r} must be positive")
        if fx_rounding is not None:
            rate_dec = fx_rounding.apply(rate_dec)
        normalized_rates[pair] = rate_dec

    # Delegate conversion through commodex.core.units using 1 unit to determine the exact
    # applied rate, then perform exact Decimal multiplication for contractual precision.
    unit_conv = convert(
        Q_(Decimal("1"), src_ccy),
        dst_ccy,
        rates=normalized_rates,
        source_currency=src_ccy,
        target_currency=dst_ccy,
    )
    applied_rate = Decimal(str(unit_conv.magnitude))
    if fx_rounding is not None:
        applied_rate = fx_rounding.apply(applied_rate)

    converted = amt * applied_rate
    if amount_rounding is not None:
        converted = amount_rounding.apply(converted)

    return FxConversionResult(
        source_amount=amt,
        source_currency=src_ccy,
        target_amount=converted,
        target_currency=dst_ccy,
        applied_rate=applied_rate,
        fx_reference=fx_reference,
    )
