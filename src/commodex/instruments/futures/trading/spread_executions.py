"""Spread executions: a package price allocated to legs that settle separately.

A calendar spread or butterfly trades at one package price, but each leg is
cleared and settled in its own contract, so each needs a price. The
allocation fixes all but one leg (the anchors, typically from the venue's
reference prices) and solves the remaining "balancing" leg so that the
ratio-weighted leg prices reproduce the package price *exactly*. A balancing
price off the tick grid, or one that cannot be exact, is refused rather than
rounded.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ..base import FuturesStrategy, FuturesTrade
from ..enums import TradeSide
from ..exceptions import (
    InvalidFuturesPriceError,
    InvalidFuturesQuantityError,
    InvalidFuturesStrategyError,
)
from ..identifiers import AccountId, InstrumentId
from ..references import PartyReference
from ..types import exact_decimal

__all__ = ["LegAllocation", "SpreadExecution", "allocate_legs"]


@dataclass(frozen=True, slots=True, kw_only=True)
class LegAllocation:
    """Per-leg prices that reproduce ``package_price`` exactly."""

    package_price: Decimal
    prices: Mapping[InstrumentId, Decimal]
    balancing_leg: InstrumentId


def allocate_legs(strategy: FuturesStrategy, package_price, anchors: Mapping, *,
                  balancing_leg: InstrumentId | str | None = None) -> LegAllocation:
    """Leg prices for ``strategy`` at ``package_price``, given ``anchors`` for every leg but one.

    ``balancing_leg`` defaults to the one leg without an anchor. Every
    anchor must be on its contract's tick grid, and so must the solved
    price.
    """
    if not isinstance(strategy, FuturesStrategy):
        raise InvalidFuturesStrategyError("Allocate a FuturesStrategy")
    package = exact_decimal(package_price, "package_price")
    fixed = {InstrumentId(k): exact_decimal(v, "anchor price") for k, v in dict(anchors).items()}
    legs = {leg.instrument.instrument_id: leg for leg in strategy.legs}
    unknown = set(fixed) - set(legs)
    if unknown:
        raise InvalidFuturesStrategyError(f"Anchors for contracts outside the strategy: {sorted(map(str, unknown))}")
    open_legs = [i for i in legs if i not in fixed]
    target = InstrumentId(balancing_leg) if balancing_leg is not None else (open_legs[0] if len(open_legs) == 1
                                                                               else None)
    if target is None or target not in legs:
        raise InvalidFuturesStrategyError("Anchor every leg except one, and name the balancing leg")
    fixed.pop(target, None)
    if set(fixed) != set(legs) - {target}:
        raise InvalidFuturesStrategyError("Every leg other than the balancing leg needs an anchor price")
    for instrument_id, price in fixed.items():
        legs[instrument_id].instrument.economics.check_on_tick(price)
    rest = sum((fixed[i] * legs[i].ratio for i in fixed), Decimal(0))
    ratio = legs[target].ratio
    solved = (package - rest) / ratio
    if solved * ratio + rest != package:
        raise InvalidFuturesPriceError("The balancing leg cannot reproduce the package price exactly")
    economics = legs[target].instrument.economics
    if not economics.is_on_tick(solved):
        raise InvalidFuturesPriceError(
            f"The balancing leg would trade at {solved}, off the tick grid of {economics.tick_size}")
    prices = {**fixed, target: solved}
    if strategy.package_price(prices) != package:  # the defining check, kept explicit
        raise InvalidFuturesPriceError("Allocated leg prices do not reproduce the package price")
    ordered = {leg.instrument.instrument_id: prices[leg.instrument.instrument_id] for leg in strategy.legs}
    return LegAllocation(package_price=package, prices=ordered, balancing_leg=target)


@dataclass(frozen=True, slots=True, kw_only=True)
class SpreadExecution:
    """One execution of ``packages`` packages of a strategy at ``package_price``."""

    execution_id: str
    strategy: FuturesStrategy
    account_id: AccountId
    side: TradeSide
    packages: int
    package_price: Decimal
    executed_at: datetime
    trade_date: date | None = None
    cleared_with: PartyReference | None = None

    def __post_init__(self):
        object.__setattr__(self, "account_id", AccountId(self.account_id))
        object.__setattr__(self, "side", TradeSide(self.side))
        if type(self.packages) is not int or self.packages <= 0:
            raise InvalidFuturesQuantityError("A spread trade is a positive whole number of packages")
        object.__setattr__(self, "package_price", exact_decimal(self.package_price, "package_price"))

    def leg_trades(self, allocation: LegAllocation) -> tuple[FuturesTrade, ...]:
        """One trade per leg at its allocated price, sized and signed by the leg ratio."""
        if allocation.package_price != self.package_price:
            raise InvalidFuturesPriceError("The allocation is for a different package price")
        trades = []
        for index, leg in enumerate(self.strategy.legs, start=1):
            signed = leg.ratio * self.packages * self.side.sign
            trades.append(FuturesTrade(
                trade_id=f"{self.execution_id}-L{index}", instrument=leg.instrument, account_id=self.account_id,
                side=TradeSide.BUY if signed > 0 else TradeSide.SELL, contracts=abs(signed),
                price=allocation.prices[leg.instrument.instrument_id], executed_at=self.executed_at,
                trade_date=self.trade_date, cleared_with=self.cleared_with))
        return tuple(trades)
