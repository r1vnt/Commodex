"""Floating prices taken from futures settlement prices, with the contract pinned for every fixing day.

Many floating prices are averages of a nearby futures contract, and the
nearby contract changes inside a pricing period when one expires. This
module pins the exact contract for each fixing day when the schedule is
built, so a later change to the chain cannot silently change a price.

* The contract is chosen as the first, second (or n-th) nearby, a named
  contract month for each period, or by a custom roll rule.
* The last-trading-day rule is a required term: keep the expiring contract
  on its last trading day, or move to the next contract on that day.
* Fixing days are the business days of the settlement calendar of the venue
  that publishes the price.
* Prices are read per pinned contract, never from an adjusted continuous
  series: adjusted prices were not published and cannot settle a contract.
* If the venue changes an expiry date, :func:`revise_schedule` creates a
  new schedule version. Fixing days already settled keep their old pins.

The pinning itself is the shared
:mod:`~commodex.instruments.observables.fixings.pinned` code, so Swaps does
not import Futures.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ...observables.fixings.pinned import (
    AveragingFixing,
    PinnedFuturesReference,
    PinnedPrice,
    PinnedReferenceError,
    custom_fixings,
    named_month_fixings,
    nearby_fixings,
)
from ..exceptions import InvalidSwapPriceRuleError
from ..legs.base import expected_fixing_dates
from ..schedules.periods import calendar_identity

__all__ = [
    "ContractSelection",
    "FuturesPriceRule",
    "LastTradingDay",
    "PinnedSchedule",
    "pin_schedule",
    "revise_schedule",
]


class ContractSelection(StrEnum):
    NEARBY = "nearby"  # the n-th nearby contract on each fixing day
    NAMED_MONTH = "named_month"  # one named contract month for each period
    CUSTOM = "custom"  # a stated roll rule


class LastTradingDay(StrEnum):
    """What a contract's last trading day does to the pricing contract."""

    KEEP_EXPIRING = "keep_expiring"  # the expiring contract still prices on its last trading day
    ROLL_TO_NEXT = "roll_to_next"  # the next contract prices from the expiring contract's last trading day


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesPriceRule:
    """Which futures contract sets a floating price on each fixing day.

    ``settlement_calendar`` is the publishing venue's calendar (a calendar
    object for the business-day functions); it decides the fixing days and is
    required. ``named_months`` maps a period's first month (``"2027-01"``) to
    the contract maturity that prices it. ``custom_rule(day, live_contracts)``
    returns one of the contracts still trading that day.
    ``roll_before_expiry`` rolls this many further fixing days before expiry.
    """

    benchmark_id: str
    product_id: str
    selection: ContractSelection
    last_trading_day: LastTradingDay
    settlement_calendar: Any
    nearby: int = 1
    named_months: Mapping[str, str] = field(default_factory=dict)
    custom_rule: Callable[[date, tuple], object] | None = None
    roll_before_expiry: int = 0
    price: PinnedPrice = PinnedPrice.DAILY_SETTLEMENT

    def __post_init__(self):
        for name in ("benchmark_id", "product_id"):
            if not isinstance(getattr(self, name), str) or not getattr(self, name).strip():
                raise InvalidSwapPriceRuleError(f"{name} is a non-empty string")
        object.__setattr__(self, "selection", ContractSelection(self.selection))
        object.__setattr__(self, "last_trading_day", LastTradingDay(self.last_trading_day))
        object.__setattr__(self, "price", PinnedPrice(self.price))
        if self.settlement_calendar is None:
            raise InvalidSwapPriceRuleError("State the settlement calendar of the venue that publishes the price")
        object.__setattr__(self, "named_months", MappingProxyType(dict(self.named_months)))
        for name in ("nearby", "roll_before_expiry"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < (1 if name == "nearby" else 0):
                raise InvalidSwapPriceRuleError(f"{name} must be an int >= {1 if name == 'nearby' else 0}")
        if (self.selection is ContractSelection.NAMED_MONTH) != bool(self.named_months):
            raise InvalidSwapPriceRuleError("A named-month rule names a contract for each period, and only it does")
        if (self.selection is ContractSelection.CUSTOM) != (self.custom_rule is not None):
            raise InvalidSwapPriceRuleError("A custom selection states its roll rule, and only it does")
        if self.selection is not ContractSelection.NEARBY and self.nearby != 1:
            raise InvalidSwapPriceRuleError("nearby applies to a nearby selection")

    @property
    def roll_offset(self) -> int:
        """Fixing days before the last trading day on which the next contract takes over."""
        return self.roll_before_expiry + (1 if self.last_trading_day is LastTradingDay.ROLL_TO_NEXT else 0)

    @property
    def calendar_name(self) -> str:
        return calendar_identity(self.settlement_calendar)


def _contract_facts(contract) -> tuple[str, str, date | None]:
    maturity = contract.maturity
    name = maturity if isinstance(maturity, str) else maturity.name
    return str(contract.instrument_id), name, contract.last_trading_date


@dataclass(frozen=True, slots=True, kw_only=True)
class PinnedSchedule:
    """A pricing period's fixing days, each pinned to one contract, as one version.

    ``chain`` records each contract's last trading date as it was known when
    the schedule was built, so a later expiry change is detectable.
    """

    rule: FuturesPriceRule
    period_start: date
    period_end: date
    version: int
    fixings: tuple[AveragingFixing, ...]
    chain: tuple[tuple[str, str, date | None], ...]
    settled_through: date | None = None  # days up to here keep their pins in any later version
    supersedes: int | None = None

    @property
    def days(self) -> tuple[date, ...]:
        return tuple(f.day for f in self.fixings)

    def pin_on(self, day: date) -> PinnedFuturesReference:
        for fixing in self.fixings:
            if fixing.day == day:
                return fixing.future
        raise InvalidSwapPriceRuleError(f"{day} is not a fixing day of this schedule")

    @property
    def contracts(self) -> tuple[str, ...]:
        """The pinned contracts, in order of first use."""
        return tuple(dict.fromkeys(str(f.future.instrument_id) for f in self.fixings))

    def series(self, published: Mapping[str, Mapping[date, Decimal]]) -> tuple[dict[date, Decimal], tuple[str, ...]]:
        """The fixing series for ``LegInputs.fixings[rule.benchmark_id]``, and the prices still missing.

        ``published`` maps each contract's fixing key (``"instrument_id:price"``,
        see :attr:`PinnedFuturesReference.fixing_key`) to its published prices.
        A series keyed by the product (a continuous series) is refused.
        """
        if self.rule.product_id in published:
            raise InvalidSwapPriceRuleError(
                f"Prices keyed by the product {self.rule.product_id} look like a continuous series; an adjusted "
                "series was never published and cannot settle a contract. Supply each contract's own prices")
        values, missing = {}, []
        for fixing in self.fixings:
            key = fixing.future.fixing_key
            price = published.get(key, {}).get(fixing.day)
            if price is None:
                missing.append(f"fixing:{key}@{fixing.day.isoformat()}")
            else:
                values[fixing.day] = price
        return values, tuple(missing)


def _pin(rule: FuturesPriceRule, days: Sequence[date], chain: Sequence, period_start: date):
    try:
        if rule.selection is ContractSelection.NEARBY:
            return nearby_fixings(days, chain, nearby=rule.nearby, roll_before_expiry=rule.roll_offset)
        if rule.selection is ContractSelection.NAMED_MONTH:
            label = period_start.strftime("%Y-%m")
            maturity = rule.named_months.get(label)
            if maturity is None:
                raise InvalidSwapPriceRuleError(f"No contract month is named for the period starting {label}")
            named = [c for c in chain if _contract_facts(c)[1] == maturity]
            if len(named) != 1:
                raise InvalidSwapPriceRuleError(f"The chain holds {len(named)} contracts for maturity {maturity}")
            return named_month_fixings(days, named[0])
        return custom_fixings(days, chain, rule.custom_rule)
    except PinnedReferenceError as exc:
        raise InvalidSwapPriceRuleError(str(exc)) from exc


def _with_price(fixings, price: PinnedPrice):
    return tuple(AveragingFixing(day=f.day, future=replace(f.future, price=price)) if f.future.price is not price
                 else f for f in fixings)


def pin_schedule(rule: FuturesPriceRule, period_start: date, period_end: date, chain: Sequence, *,
                 version: int = 1) -> PinnedSchedule:
    """Pin a contract to every fixing day of ``[period_start, period_end]`` on the venue's settlement calendar."""
    days = expected_fixing_dates(period_start, period_end, rule.settlement_calendar)
    if not days:
        raise InvalidSwapPriceRuleError(f"No settlement day of {rule.calendar_name} falls in {period_start} to "
                                        f"{period_end}")
    for contract in chain:
        if str(contract.product_id) != rule.product_id:
            raise InvalidSwapPriceRuleError(f"{contract.instrument_id} is not a {rule.product_id} contract")
    fixings = _with_price(_pin(rule, days, chain, period_start), rule.price)
    return PinnedSchedule(rule=rule, period_start=period_start, period_end=period_end, version=version,
                          fixings=fixings, chain=tuple(_contract_facts(c) for c in chain))


def revise_schedule(schedule: PinnedSchedule, chain: Sequence, *, settled_through: date | None) -> PinnedSchedule:
    """A new schedule version for a changed chain (a venue moved an expiry), keeping settled days' pins.

    Returns ``schedule`` itself when the change moves no pin. Days up to
    ``settled_through`` keep exactly the contracts they were pinned to.
    """
    fresh = pin_schedule(schedule.rule, schedule.period_start, schedule.period_end, chain,
                         version=schedule.version + 1)
    keep = settled_through or date.min
    merged = tuple(old if old.day <= keep else new for old, new in zip(schedule.fixings, fresh.fixings, strict=True))
    if merged == schedule.fixings and fresh.chain == schedule.chain:
        return schedule
    return PinnedSchedule(rule=schedule.rule, period_start=schedule.period_start, period_end=schedule.period_end,
                          version=schedule.version + 1, fixings=merged, chain=fresh.chain,
                          settled_through=settled_through, supersedes=schedule.version)
