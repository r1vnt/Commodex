"""Exposure by settlement currency.

Contracts and physical quantity are reported per settlement currency. A
notional is added only where the caller supplies a price for the contract;
a contract without one is listed as missing, never valued at zero.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from ..types import exact_decimal
from .contracts import FuturesExposure

__all__ = ["CurrencyExposure", "currency_exposure"]


@dataclass(frozen=True, slots=True, kw_only=True)
class CurrencyExposure:
    currency: str
    long_contracts: int
    short_contracts: int  # negative or zero
    instruments: tuple[str, ...]
    long_notional: Decimal | None = None  # contract value at the supplied prices, if every price was supplied
    short_notional: Decimal | None = None
    missing_prices: tuple[str, ...] = ()


def currency_exposure(exposures: Iterable[FuturesExposure], *,
                      prices: Mapping[str, object] | None = None) -> tuple[CurrencyExposure, ...]:
    """Per settlement currency: contracts by side, and notional at ``prices`` (instrument id -> price)."""
    groups: dict[str, list[FuturesExposure]] = defaultdict(list)
    for e in exposures:
        groups[e.settlement_currency].append(e)
    result = []
    for currency, items in sorted(groups.items()):
        missing = sorted({e.instrument_id for e in items if prices is None or e.instrument_id not in prices})
        long_notional = short_notional = None
        if prices is not None and not missing:
            long_notional, short_notional = Decimal(0), Decimal(0)
            for e in items:
                value = exact_decimal(prices[e.instrument_id], e.instrument_id) * e.point_value * e.contracts
                if e.contracts > 0:
                    long_notional += value
                else:
                    short_notional += value
        result.append(CurrencyExposure(
            currency=currency, long_contracts=sum(e.contracts for e in items if e.contracts > 0),
            short_contracts=sum(e.contracts for e in items if e.contracts < 0),
            instruments=tuple(sorted({e.instrument_id for e in items})), long_notional=long_notional,
            short_notional=short_notional, missing_prices=tuple(missing) if prices is not None else ()))
    return tuple(result)
