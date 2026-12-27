"""Power swaps (section 15.3).

Power settles hour by hour. For each eligible hour the floating leg pays that
hour's price times that hour's volume, and the period amount is the sum:

    C = sum_h  v_h x p_h

A simple average price times the total volume gives the wrong amount whenever
volume varies by hour. :func:`hourly_amounts` does the hour-by-hour sum for
every leg of a swap and returns ordinary :class:`LegPeriodAmount` records, so
netting and payments (``settlement.netting_groups(..., amounts=...)``) use
them unchanged.

Hours are counted on the leg's day boundary in its time zone, so a
clock-change day has 23 or 25 hours. Peak and off-peak hours are the
market's definition, supplied as :class:`EligibleHours`; none is built in.

* base and peak swaps: eligible hours and the day boundary are stated;
* shaped swaps: a volume for each hour, which sets each period's total;
* day-ahead against real-time: two prices for the same hours;
* zone or node spreads: two locations on matched hours;
* heat-rate swaps: power against gas times a fixed heat rate;
* strike-price contracts: a reference price against a strike, with the
  contract's negative-price rule;
* virtual power purchase agreements: metered output at a fixed price, with a
  settlement floor or a share of the output.

Congestion rights and full power purchase agreements belong in ``power/``;
they can use these legs.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar

from ...base.parties import PartyRole
from ..base import SwapInstrument, SwapLeg, SwapLegPeriod
from ..contracts.contracts_for_difference import strike_price_contract
from ..contracts.fixed_floating import FIXED_LEG
from ..enums import AmountStatus, LegKind, QuantityKind, RateBasis
from ..exceptions import InvalidSwapContractError, InvalidSwapQuantityError
from ..legs.base import LegInputs, LegPeriodAmount, evaluate_period, finish
from ..legs.fixed import base_fixed_price
from ..quantities.rates import EligibleHours
from ..quantities.schedules import per_period_quantity
from ..types import LegSchedule
from .common import SectorSwap, decimal, text

__all__ = [
    "DayAheadRealTimeSwap",
    "HeatRateSwap",
    "HourlyVolumes",
    "NegativePriceRule",
    "PowerProduct",
    "PowerSwap",
    "ShapedPowerSwap",
    "StrikePriceContract",
    "VirtualPPA",
    "ZoneSpreadSwap",
    "delivery_hours",
    "hourly_amounts",
    "settle_by_the_hour",
    "shaped_power_swap",
    "virtual_ppa",
]

_HOUR = timedelta(hours=1)


class PowerProduct(StrEnum):
    BASE = "base"  # every hour
    PEAK = "peak"  # the market's peak hours, supplied
    OFF_PEAK = "off_peak"  # the market's off-peak hours, supplied
    CUSTOM = "custom"  # a named block, supplied


class NegativePriceRule(StrEnum):
    """What a strike-price contract or VPPA does in an hour with a negative reference price."""

    PAY_AS_USUAL = "pay_as_usual"  # negative prices settle like any other
    NO_PAYMENT_IN_NEGATIVE_HOURS = "no_payment_in_negative_hours"  # the hour is left out of both legs
    REFERENCE_FLOORED_AT_ZERO = "reference_floored_at_zero"  # the reference counts as zero in that hour


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        raise InvalidSwapQuantityError(f"Hourly data needs time-zone aware hours; {moment} has none")
    return moment.astimezone(UTC)


def _keyed(values: Mapping[datetime, object], name: str) -> dict[datetime, Decimal]:
    return {_utc(k): decimal(v, f"{name} at {k}", allow_negative=True) for k, v in values.items()}


def delivery_hours(leg: SwapLeg, period: SwapLegPeriod, eligible: EligibleHours | None = None,
                   calendar=None) -> tuple[datetime, ...]:
    """The start of every delivery hour of ``period`` (UTC), on the leg's day boundary, optionally only eligible ones."""
    boundary = leg.schedule.day_boundary
    if boundary is None:
        raise InvalidSwapContractError(f"Leg {leg.leg_id} settles by the hour; state its day boundary")
    start, end = boundary.window(period.accrual_start, period.accrual_end)
    zone, offset = start.tzinfo, timedelta(hours=boundary.start.hour, minutes=boundary.start.minute)
    moment, finish_at, hours = start.astimezone(UTC), end.astimezone(UTC), []
    while moment < finish_at:
        local = moment.astimezone(zone)
        day = (local.replace(tzinfo=None) - offset).date()
        if eligible is None or eligible.covers(day, local.hour, calendar):
            hours.append(moment)
        moment += _HOUR
    return tuple(hours)


@dataclass(frozen=True, slots=True, kw_only=True)
class HourlyVolumes:
    """Volume per delivery hour: a flat rate (MW for one hour gives MWh) or an explicit value for each hour."""

    unit: str
    rate: Decimal | None = None
    by_hour: Mapping[datetime, Decimal] = field(default_factory=dict)

    def __post_init__(self):
        text(self.unit, "unit")
        if (self.rate is None) == (not self.by_hour):
            raise InvalidSwapQuantityError("Give a flat hourly rate or a volume for each hour, not both")
        if self.rate is not None:
            object.__setattr__(self, "rate", decimal(self.rate, "rate"))
        by_hour = _keyed(self.by_hour, "volume")
        if any(v < 0 for v in by_hour.values()):
            raise InvalidSwapQuantityError("Hourly volumes are never negative; the leg's roles say who pays")
        object.__setattr__(self, "by_hour", by_hour)

    def volume(self, hour: datetime) -> Decimal | None:
        return self.rate if self.rate is not None else self.by_hour.get(_utc(hour))


def _hour_set(leg: SwapLeg, period: SwapLegPeriod, eligible, calendar):
    rule_hours = leg.quantity_rule.eligible_hours
    return delivery_hours(leg, period, eligible if eligible is not None else rule_hours, calendar)


def hourly_amounts(swap: SwapInstrument, prices: Mapping[str, Mapping[datetime, object]], volumes: HourlyVolumes,
                   *, eligible: EligibleHours | None = None, negative_rule: NegativePriceRule | str =
                   NegativePriceRule.PAY_AS_USUAL, price_floor=None, reference: str | None = None,
                   inputs: LegInputs | None = None, calendar=None,
                   leg_ids: Iterable[str] | None = None) -> tuple[LegPeriodAmount, ...]:
    """Every leg period's amount settled hour by hour.

    ``prices`` maps each benchmark id to its price for each hour (aware hour
    starts). A floating leg pays ``sum(volume_h x (multiplier x price_h +
    differential))`` over its eligible hours; a fixed leg pays its price on the
    same hours' volume. Any eligible hour without a price or volume leaves
    the period unresolved, listing the missing hours.

    ``negative_rule`` and ``price_floor`` apply to the ``reference``
    benchmark (the single floating benchmark when not named): an hour can be
    left out of both legs, or the reference counted at zero or at the floor.
    Legs not settled by the hour (``leg_ids`` excludes them) are evaluated
    normally from ``inputs``.
    """
    negative_rule = NegativePriceRule(negative_rule)
    floor = None if price_floor is None else decimal(price_floor, "price_floor", allow_negative=True)
    series = {b: _keyed(p, f"price of {b}") for b, p in prices.items()}
    floating = [leg for leg in swap.legs if leg.kind is LegKind.FLOATING]
    if reference is None and (negative_rule is not NegativePriceRule.PAY_AS_USUAL or floor is not None):
        ids = {b.benchmark_id for leg in floating for b in leg.benchmarks}
        if len(ids) != 1:
            raise InvalidSwapContractError("Name the reference benchmark the negative-price rule or floor applies to")
        (reference,) = ids
    hourly_ids = {str(leg.leg_id) for leg in swap.legs} if leg_ids is None else set(map(str, leg_ids))
    inputs = inputs or LegInputs()
    results: list[LegPeriodAmount] = []
    for leg in swap.legs:
        periods = swap.periods(leg.leg_id, calendar=calendar)
        if str(leg.leg_id) not in hourly_ids:
            fx = (swap.settlement_terms.fx_for(leg.price_rule.price_currency, leg.payment_currency)
                  if leg.converted else None)
            results.extend(evaluate_period(leg, p, inputs, fx=fx) for p in periods)
            continue
        if leg.kind not in (LegKind.FIXED, LegKind.FLOATING):
            raise InvalidSwapContractError(f"Leg {leg.leg_id} ({leg.kind}) cannot be settled by the hour")
        if volumes.unit != leg.quantity_rule.unit:
            raise InvalidSwapQuantityError(f"Hourly volumes are in {volumes.unit}; leg {leg.leg_id} measures "
                                           f"{leg.quantity_rule.unit}")
        for period in periods:
            results.append(_settle_hours(leg, period, series, volumes, eligible, negative_rule, floor,
                                         reference, inputs, calendar))
    return tuple(results)


def _settle_hours(leg, period, series, volumes, eligible, negative_rule, floor, reference, inputs, calendar):
    rule = leg.price_rule
    hours = _hour_set(leg, period, eligible, calendar)
    ref_prices = series.get(reference, {}) if reference is not None else {}
    total_volume = total_amount = Decimal(0)
    missing: list[str] = []
    excluded = 0
    fixed_price = None
    if leg.kind is LegKind.FIXED:
        fixed_price = rule.multiplier * base_fixed_price(rule, period.accrual_start) + rule.differential
    benchmark = None
    if leg.kind is LegKind.FLOATING:
        if len(leg.benchmarks) != 1:
            raise InvalidSwapContractError(f"Leg {leg.leg_id} settles by the hour on one benchmark")
        benchmark = leg.benchmarks[0]
    for hour in hours:
        volume = volumes.volume(hour)
        if volume is None:
            missing.append(f"volume@{hour.isoformat()}")
            continue
        ref = ref_prices.get(hour) if reference is not None else None
        if reference is not None and ref is None:
            missing.append(f"fixing:{reference}@{hour.isoformat()}")
            continue
        if ref is not None and ref < 0 and negative_rule is NegativePriceRule.NO_PAYMENT_IN_NEGATIVE_HOURS:
            excluded += 1
            continue
        if fixed_price is not None:
            price = fixed_price
        else:
            raw = series.get(benchmark.benchmark_id, {}).get(hour)
            if raw is None:
                missing.append(f"fixing:{benchmark.benchmark_id}@{hour.isoformat()}")
                continue
            if benchmark.benchmark_id == reference:
                if negative_rule is NegativePriceRule.REFERENCE_FLOORED_AT_ZERO and raw < 0:
                    raw = Decimal(0)
                if floor is not None and raw < floor:
                    raw = floor
            price = rule.multiplier * raw + rule.differential
        total_volume += volume
        total_amount += volume * price
    status = AmountStatus.UNRESOLVED if missing else AmountStatus.RESOLVED
    average = (total_amount / total_volume) if total_volume and not missing else None
    return finish(leg, period, price=average if fixed_price is None else fixed_price,
                  quantity=None if missing else total_volume, price_amount=None if missing else total_amount,
                  status=status, inputs=inputs, missing=missing,
                  components={"settlement": "hourly", "hours": len(hours), "hours_excluded": excluded or None,
                              "negative_price_rule": negative_rule.value if reference else None,
                              "price_floor": floor})


# -- sector classes ----------------------------------------------------------------
def _same_hours(sector: SectorSwap, legs: Iterable[SwapLeg], why: str) -> None:
    legs = tuple(legs)
    shapes = {(leg.schedule.day_boundary, leg.quantity_rule.eligible_hours) for leg in legs}
    if len(shapes) != 1:
        sector._fail(f"{why}: every leg settles on the same hours and day boundary")


@dataclass(frozen=True, slots=True, kw_only=True)
class PowerSwap(SectorSwap):
    """Base, peak or off-peak power swap: hourly prices on stated eligible hours and day boundary.

    Every leg states a power-day boundary in the market's time zone, so
    clock-change days count 23 or 25 hours. Peak, off-peak and custom
    products name the market's eligible hours; a base product covers all.
    """

    sector: ClassVar[str] = "power.base_peak"

    product: PowerProduct
    eligible_hours: EligibleHours | None = None

    def _check(self) -> None:
        object.__setattr__(self, "product", PowerProduct(self.product))
        if self.product is PowerProduct.BASE:
            if self.eligible_hours is not None and self.eligible_hours.hours != ((0, 24),):
                self._fail("a base product covers every hour; use PEAK or CUSTOM for a block")
        elif not isinstance(self.eligible_hours, EligibleHours):
            self._fail(f"a {self.product.value} product names the market's eligible hours")
        for leg in self.swap.legs:
            if leg.schedule.day_boundary is None:
                self._fail(f"leg {leg.leg_id} states the power-day boundary and its time zone")
            rule = leg.quantity_rule
            hourly = rule.kind is QuantityKind.RATE_BASED and rule.rate_basis is RateBasis.HOURS
            if hourly and self.product is not PowerProduct.BASE and rule.eligible_hours != self.eligible_hours:
                self._fail(f"leg {leg.leg_id} counts hours other than the product's {self.eligible_hours.name}")
        self._require_floating("A power swap")
        self._require_dimension("A power swap", "energy")

    def amounts(self, prices, volumes: HourlyVolumes, **options) -> tuple[LegPeriodAmount, ...]:
        """Every leg period settled hour by hour on the product's eligible hours."""
        return hourly_amounts(self.swap, prices, volumes, eligible=self.eligible_hours, **options)


@dataclass(frozen=True, slots=True, kw_only=True)
class ShapedPowerSwap(SectorSwap):
    """A volume for each hour. Each period's leg quantity is the sum of its hours' volumes.

    Settle with :meth:`amounts`: the floating leg multiplies each hour's
    price by that hour's volume and adds them up.
    """

    sector: ClassVar[str] = "power.shaped"

    shape: HourlyVolumes

    def _check(self) -> None:
        if not isinstance(self.shape, HourlyVolumes) or not self.shape.by_hour:
            self._fail("a shaped swap states a volume for each hour")
        self._require_floating("A shaped power swap")
        for leg in self.swap.legs:
            for period in self.swap.periods(leg.leg_id):
                hours = delivery_hours(leg, period)
                gaps = [h for h in hours if self.shape.volume(h) is None]
                if gaps:
                    self._fail(f"leg {leg.leg_id} has no volume for {len(gaps)} hour(s) from {gaps[0].isoformat()}")
                total = sum((self.shape.volume(h) for h in hours), start=Decimal(0))
                if period.quantity is not None and period.quantity != total:
                    self._fail(f"leg {leg.leg_id} period {period.period_id} quantity {period.quantity} is not the "
                               f"shape's {total}")

    def amounts(self, prices, **options) -> tuple[LegPeriodAmount, ...]:
        return hourly_amounts(self.swap, prices, self.shape, **options)


@dataclass(frozen=True, slots=True, kw_only=True)
class DayAheadRealTimeSwap(SectorSwap):
    """Day-ahead against real-time: two prices for the same hours."""

    sector: ClassVar[str] = "power.day_ahead_real_time"

    day_ahead: str
    real_time: str

    def _check(self) -> None:
        da, rt = text(self.day_ahead, "day_ahead"), text(self.real_time, "real_time")
        if da == rt:
            self._fail("day-ahead and real-time are two different prices")
        self._require_benchmarks({"day-ahead": da, "real-time": rt})
        _same_hours(self, self._require_floating("A day-ahead/real-time swap", count=2), "Day-ahead/real-time")


@dataclass(frozen=True, slots=True, kw_only=True)
class ZoneSpreadSwap(SectorSwap):
    """Two zones or nodes on matched hours."""

    sector: ClassVar[str] = "power.zone_spread"

    first_location: str
    second_location: str

    def _check(self) -> None:
        first, second = text(self.first_location, "first_location"), text(self.second_location, "second_location")
        if first == second:
            self._fail("a zone spread prices two locations")
        self._require_benchmarks({"first location": first, "second location": second})
        _same_hours(self, self._require_floating("A zone spread", count=2), "A zone spread")


@dataclass(frozen=True, slots=True, kw_only=True)
class HeatRateSwap(SectorSwap):
    """Power against gas times a fixed heat rate: each period's gas volume is power volume x heat rate."""

    sector: ClassVar[str] = "power.heat_rate"

    heat_rate: Decimal
    power_leg: str = "POWER"
    gas_leg: str = "GAS"

    def _check(self) -> None:
        object.__setattr__(self, "heat_rate", decimal(self.heat_rate, "heat_rate", positive=True))
        power, gas = self._legs((self.power_leg, self.gas_leg))
        for p_period, g_period in zip(self.swap.periods(power.leg_id), self.swap.periods(gas.leg_id), strict=False):
            if p_period.quantity is None or g_period.quantity is None:
                continue
            if g_period.quantity != p_period.quantity * self.heat_rate:
                self._fail(f"gas volume {g_period.quantity} is not power {p_period.quantity} x heat rate "
                           f"{self.heat_rate}")
        if self.swap.conventions.common_pricing is None:
            self._fail("a heat-rate swap states whether common pricing applies")


@dataclass(frozen=True, slots=True, kw_only=True)
class StrikePriceContract(SectorSwap):
    """A reference price against a strike, with the contract's negative-price rule.

    The generator receives the strike and pays the reference on its volume.
    Settle hour by hour with :meth:`amounts`, which applies ``negative_rule``.
    """

    sector: ClassVar[str] = "power.strike_price"

    negative_rule: NegativePriceRule = NegativePriceRule.PAY_AS_USUAL

    def _check(self) -> None:
        object.__setattr__(self, "negative_rule", NegativePriceRule(self.negative_rule))
        self._require_floating("A strike-price contract", count=1)
        if len(self.fixed_legs) != 1:
            self._fail("a strike-price contract has one strike (fixed) leg")
        _same_hours(self, self.swap.legs, "A strike-price contract")

    @property
    def reference(self) -> str:
        return self.floating_legs[0].benchmarks[0].benchmark_id

    def amounts(self, prices, volumes: HourlyVolumes, **options) -> tuple[LegPeriodAmount, ...]:
        return hourly_amounts(self.swap, prices, volumes, negative_rule=self.negative_rule,
                              reference=self.reference, **options)


@dataclass(frozen=True, slots=True, kw_only=True)
class VirtualPPA(SectorSwap):
    """Virtual power purchase: metered output at a fixed price, with a settlement floor or an output share.

    ``settlement_floor`` is the lowest reference price used in settlement;
    ``share`` is the part of metered output the agreement covers (it is on the
    legs' production quantity). The output is metered: until it is supplied
    the period is unresolved, never estimated.
    """

    sector: ClassVar[str] = "power.virtual_ppa"

    settlement_floor: Decimal | None = None
    negative_rule: NegativePriceRule = NegativePriceRule.PAY_AS_USUAL

    def _check(self) -> None:
        object.__setattr__(self, "negative_rule", NegativePriceRule(self.negative_rule))
        if self.settlement_floor is not None:
            object.__setattr__(self, "settlement_floor",
                               decimal(self.settlement_floor, "settlement_floor", allow_negative=True))
        self._require_floating("A virtual PPA", count=1)
        for leg in self.swap.legs:
            if leg.quantity_rule.kind is not QuantityKind.PRODUCTION_LINKED:
                self._fail(f"leg {leg.leg_id} settles on metered output (a production-linked quantity)")

    @property
    def share(self) -> Decimal:
        return self.swap.legs[0].quantity_rule.share

    def amounts(self, prices, metered: HourlyVolumes, **options) -> tuple[LegPeriodAmount, ...]:
        """Hourly settlement on metered output times the agreement's share."""
        share = self.share
        covered = metered if share == 1 else HourlyVolumes(
            unit=metered.unit, rate=None if metered.rate is None else metered.rate * share,
            by_hour={h: v * share for h, v in metered.by_hour.items()})
        return hourly_amounts(self.swap, prices, covered, negative_rule=self.negative_rule,
                              price_floor=self.settlement_floor,
                              reference=self.floating_legs[0].benchmarks[0].benchmark_id, **options)


def _rate_volumes(sector: SectorSwap) -> HourlyVolumes | None:
    """The flat hourly volume every leg states (an hourly rate-based quantity), or None."""
    rules = [leg.quantity_rule for leg in sector.swap.legs]
    if not all(r.kind is QuantityKind.RATE_BASED and r.rate_basis is RateBasis.HOURS for r in rules):
        return None
    rates = {(r.unit, r.rate) for r in rules}
    if len(rates) != 1:
        return None
    ((unit, rate),) = rates
    return HourlyVolumes(unit=unit, rate=rate)


def settle_by_the_hour(sector, prices: Mapping[str, Mapping[datetime, object]], volumes: HourlyVolumes | None = None,
                       *, inputs: LegInputs | None = None, calendar=None) -> tuple[LegPeriodAmount, ...] | None:
    """Every leg period of a power sector swap settled hour by hour, or None when the sector does not settle so.

    This is what the resolution engine calls when it resolves a sector wrapper
    with hourly prices. Volumes: a shaped swap uses its own shape; a VPPA
    uses the metered ``volumes`` and stays on the ordinary (unresolved,
    production-linked) path until they are supplied; base, peak and strike-price
    swaps use ``volumes`` when given, else the hourly rate their legs state.
    """
    options = {"inputs": inputs, "calendar": calendar}
    if isinstance(sector, ShapedPowerSwap):
        return sector.amounts(prices, **options)
    if isinstance(sector, VirtualPPA):
        return None if volumes is None else sector.amounts(prices, volumes, **options)
    if isinstance(sector, PowerSwap | StrikePriceContract):
        volumes = volumes if volumes is not None else _rate_volumes(sector)
        return None if volumes is None else sector.amounts(prices, volumes, **options)
    return None


def shaped_power_swap(*, instrument_id: str, specification, trade_date: date, effective_date: date,
                      termination_date: date, commodity, benchmark, fixed_price, currency: str,
                      schedule: LegSchedule, shape: HourlyVolumes, fixed_payer=PartyRole.FIXED_PAYER,
                      floating_payer=PartyRole.FLOATING_PAYER, **options) -> ShapedPowerSwap:
    """A fixed-floating power swap whose period volumes are the sums of an hourly shape."""
    from ..contracts.fixed_floating import fixed_floating_swap

    if schedule.day_boundary is None:
        raise InvalidSwapContractError("A shaped swap states the power-day boundary on its schedule")
    probe = fixed_floating_swap(instrument_id=instrument_id, specification=specification, trade_date=trade_date,
                                effective_date=effective_date, termination_date=termination_date,
                                commodity=commodity, benchmark=benchmark, currency=currency, schedule=schedule,
                                fixed_price=fixed_price, quantity="1", unit=shape.unit)
    leg = probe.leg(FIXED_LEG)
    totals = {}
    for period in probe.periods(FIXED_LEG):
        hours = delivery_hours(leg, period)
        gaps = [h for h in hours if shape.volume(h) is None]
        if gaps:
            raise InvalidSwapQuantityError(f"The shape has no volume for {gaps[0].isoformat()}")
        totals[period.accrual_start] = sum((shape.volume(h) for h in hours), start=Decimal(0))
    rule = per_period_quantity(schedule, effective_date, termination_date, unit=shape.unit, values=totals)
    swap = fixed_floating_swap(instrument_id=instrument_id, specification=specification, trade_date=trade_date,
                               effective_date=effective_date, termination_date=termination_date,
                               commodity=commodity, benchmark=benchmark, currency=currency, schedule=schedule,
                               fixed_price=fixed_price, quantity_rule=rule, fixed_payer=fixed_payer,
                               floating_payer=floating_payer, **options)
    return ShapedPowerSwap(swap=swap, shape=shape)


def virtual_ppa(*, instrument_id: str, specification, trade_date: date, effective_date: date,
                termination_date: date, commodity, reference, strike_price, currency: str, schedule: LegSchedule,
                production_key: str, unit: str = "MWh", share=1, settlement_floor=None,
                negative_rule: NegativePriceRule | str = NegativePriceRule.PAY_AS_USUAL, **options) -> VirtualPPA:
    """A VPPA: the generator receives the strike and pays the reference on its metered output."""
    swap = strike_price_contract(instrument_id=instrument_id, specification=specification, trade_date=trade_date,
                                 effective_date=effective_date, termination_date=termination_date,
                                 commodity=commodity, reference=reference, strike_price=strike_price,
                                 currency=currency, schedule=schedule, unit=unit, production_key=production_key,
                                 share=share, **options)
    return VirtualPPA(swap=swap, settlement_floor=settlement_floor, negative_rule=negative_rule)

