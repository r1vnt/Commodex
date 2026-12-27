"""The price fields a swap involves, kept apart so none is mistaken for another.

==========================  ============================================================
``contract_fixed_price``    the fixed price in the contract, per period
``market_swap_price``       today's fixed price for a comparable swap (supplied)
``fixing``                  one published floating price, on one day
``running_average``         the average of the fixings known so far; information only
``period_price``            a period's final price, once every input is final
``forward_price``           a curve value for a fixing day not yet observed (supplied)
==========================  ============================================================

A market swap price is never written into the contract, and a running
average is never a period price. Forward prices always name their declared
curve, so a futures-price curve is never read as a forward-price curve.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ...base.curves import CurveDeclaration
from ..enums import AmountStatus, LegKind
from ..exceptions import SwapValidationError
from ..resolution.engine import SwapResolutionEngine, SwapResolutionInputs

__all__ = ["SwapPrice", "SwapPriceField", "SwapPriceSet", "resolution_prices"]


class SwapPriceField(StrEnum):
    CONTRACT_FIXED_PRICE = "contract_fixed_price"
    MARKET_SWAP_PRICE = "market_swap_price"
    FIXING = "fixing"
    RUNNING_AVERAGE = "running_average"
    PERIOD_PRICE = "period_price"
    FORWARD_PRICE = "forward_price"


def _aware(value, name):
    if value is not None and (not isinstance(value, datetime) or value.utcoffset() is None):
        raise SwapValidationError(f"{name} must be a timezone-aware datetime")


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapPrice:
    """One price, labelled with what it is, what it is for and where it came from."""

    field: SwapPriceField
    value: Decimal
    currency: str
    source: str
    instrument_id: str | None = None
    leg_id: str | None = None
    period_id: str | None = None
    benchmark_id: str | None = None
    contract_id: str | None = None  # the pinned futures contract a fixing or forward price refers to
    on: date | None = None  # the fixing day, or the day a forward price is for
    unit: str | None = None
    observed_at: datetime | None = None
    received_at: datetime | None = None
    curve: CurveDeclaration | None = None

    def __post_init__(self):
        object.__setattr__(self, "field", SwapPriceField(self.field))
        if isinstance(self.value, (bool, float)):
            raise SwapValidationError("A price is exact; pass a Decimal, int or string")
        object.__setattr__(self, "value", Decimal(str(self.value)))
        _aware(self.observed_at, "observed_at")
        _aware(self.received_at, "received_at")
        if self.field is SwapPriceField.FORWARD_PRICE and (self.curve is None or self.on is None):
            raise SwapValidationError("A forward price names its declared curve and the day it is for")
        if self.curve is not None and not isinstance(self.curve, CurveDeclaration):
            raise SwapValidationError("curve must be a CurveDeclaration")
        if self.field is SwapPriceField.FIXING and (self.on is None or self.benchmark_id is None):
            raise SwapValidationError("A fixing names its benchmark and day")
        if self.field is SwapPriceField.MARKET_SWAP_PRICE and self.received_at is None:
            raise SwapValidationError("A market swap price says when it was received")


@dataclass(frozen=True, slots=True)
class SwapPriceSet:
    prices: tuple[SwapPrice, ...]

    def __post_init__(self):
        object.__setattr__(self, "prices", tuple(self.prices))
        if not all(isinstance(p, SwapPrice) for p in self.prices):
            raise SwapValidationError("A price set holds SwapPrice records")

    def of(self, field: SwapPriceField | str, **match) -> tuple[SwapPrice, ...]:
        """Prices of one field whose attributes equal every ``match`` value."""
        field = SwapPriceField(field)
        return tuple(p for p in self.prices if p.field is field
                     and all(getattr(p, k) == v for k, v in match.items()))

    def known_at(self, cutoff: datetime) -> SwapPriceSet:
        """Only prices received by ``cutoff``; prices with no receipt time are contractual and always kept."""
        return SwapPriceSet(tuple(p for p in self.prices if p.received_at is None or p.received_at <= cutoff))


def resolution_prices(swap, context, inputs: SwapResolutionInputs | None = None, *,
                      extra: Iterable[SwapPrice] = (), include_running_averages: bool | None = None) -> SwapPriceSet:
    """Contract fixed prices, fixings, running averages and period prices from a resolution, plus ``extra``.

    ``extra`` carries supplied market swap prices and forward prices. Running
    averages follow the missing-data policy (shown only under ``provisional``)
    unless ``include_running_averages`` says otherwise.
    """
    show_running = context.shows_estimates if include_running_averages is None else include_running_averages
    engine = SwapResolutionEngine()
    state = engine.run(swap, context, inputs)
    resolved = engine.finish(state)
    instrument = state.terms.instrument
    iid = str(instrument.instrument_id)
    market = state.pricing.inputs
    day = context.effective_at.date()
    prices: list[SwapPrice] = []
    for p in resolved.periods:
        leg = instrument.leg(p.leg_id)
        amount = p.amount
        unit = leg.price_rule.price_unit
        currency = str(leg.price_rule.price_currency)
        base = {"instrument_id": iid, "leg_id": p.leg_id, "period_id": p.period_id, "currency": currency,
                "unit": unit}
        if leg.kind is LegKind.FIXED and amount is not None and amount.price is not None:
            prices.append(SwapPrice(field=SwapPriceField.CONTRACT_FIXED_PRICE, value=amount.price, source="contract",
                                    **base))
            continue
        if amount is None:
            continue
        for observation in amount.observations:
            series = market.fixings.get(observation.benchmark_id, {})
            prices += [SwapPrice(field=SwapPriceField.FIXING, value=series[d], source="resolution",
                                 benchmark_id=observation.benchmark_id, on=d, **base)
                       for d in observation.used if d in series and d <= day]
        if p.status is AmountStatus.RESOLVED and p.average is not None:
            prices.append(SwapPrice(field=SwapPriceField.PERIOD_PRICE, value=p.average, source="resolution", **base))
        elif show_running and amount.status is AmountStatus.PROVISIONAL and amount.price is not None:
            prices.append(SwapPrice(field=SwapPriceField.RUNNING_AVERAGE, value=amount.price, source="resolution",
                                    **base))
    return SwapPriceSet((*prices, *extra))
