"""Gas and LNG swaps (section 15.2).

* Fixed-floating gas swaps settle on a final futures settlement, a monthly
  index or a daily average; the method is a required term because the three
  give different prices for the same month.
* Basis swaps price a hub index against a futures settlement. The two legs
  may fix on different dates: the futures leg on one day near expiry, before
  the month starts, and the index leg when it is published at the start of the
  month. Each leg keeps its own fixing window.
* Daily index (swing) swaps fix every gas day.
* Oil-linked gas and LNG swaps use lagged averages (``6-1-3``), slopes and
  thresholds, built with the existing formula engine.
* Hub spreads convert currency and energy units under stated terms.

Gas-day starts, hubs, calendars and slopes are configuration.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar

from ...base.parties import PartyRole
from ...cashflows.schedules.frequencies import ScheduleFrequency
from ..contracts.common import build_leg, build_swap
from ..legs.fixed import fixed_rule
from ..legs.floating import floating_rule
from ..legs.formula import FormulaComponent, FormulaDefinition, formula_rule
from ..pricing.formulas import SlopeBand
from ..pricing.futures_based import FuturesPriceRule
from ..pricing.lagged import LaggedAverage
from ..types import LegQuantityRule, LegRounding, LegSchedule
from .common import SectorSwap, decimal, frequency_of, text, unit_dimension

__all__ = [
    "DailyIndexSwap",
    "GasBasisSwap",
    "GasPriceMethod",
    "GasSwap",
    "HubSpreadSwap",
    "OilLinkedGasSwap",
    "gas_basis_swap",
    "oil_linked_gas_swap",
]

FUTURES_LEG = "FUTURES"
INDEX_LEG = "INDEX"
FORMULA_LEG = "FORMULA"
FIXED_LEG = "FIXED"


class GasPriceMethod(StrEnum):
    FINAL_FUTURES_SETTLEMENT = "final_futures_settlement"  # one price: the delivery month's final settlement
    MONTH_INDEX = "month_index"  # one published monthly index
    DAILY_AVERAGE = "daily_average"  # the average of daily gas-day prices


def _is_gas_day(leg) -> bool:
    boundary = leg.schedule.day_boundary
    return boundary is not None and boundary.name == "gas_day"


@dataclass(frozen=True, slots=True, kw_only=True)
class GasSwap(SectorSwap):
    """Fixed-floating gas swap with its price method stated.

    A final futures settlement is one fixing and needs the ``futures_rule``
    that names the delivery-month contract. A month index is one published
    price. A daily average fixes each gas day, so the floating leg states the
    contract's gas-day boundary.
    """

    sector: ClassVar[str] = "gas.fixed_floating"

    method: GasPriceMethod
    futures_rule: FuturesPriceRule | None = None

    def _check(self) -> None:
        object.__setattr__(self, "method", GasPriceMethod(self.method))
        (leg,) = self._require_floating("A fixed-floating gas swap", count=1)
        if self.method is GasPriceMethod.DAILY_AVERAGE:
            self._require_averaging("A daily-average gas swap")
            if not _is_gas_day(leg):
                self._fail("a daily average fixes over gas days; state the gas-day boundary on the floating leg")
        else:
            self._require_single_fixing(f"A {self.method.value.replace('_', ' ')} gas swap")
        if self.method is GasPriceMethod.FINAL_FUTURES_SETTLEMENT:
            if not isinstance(self.futures_rule, FuturesPriceRule):
                self._fail("a final futures settlement names the contract through a futures rule")
            self._require_benchmarks({"futures": self.futures_rule.benchmark_id})
        elif self.futures_rule is not None:
            self._fail(f"a {self.method.value} swap has no futures rule")
        self._require_price_conversion("A gas swap")


@dataclass(frozen=True, slots=True, kw_only=True)
class GasBasisSwap(SectorSwap):
    """A hub index leg against a futures settlement leg, each fixing on its own date.

    Both legs are single fixings. They are not averaged together, so no
    common pricing term is needed and their fixing dates may differ.
    """

    sector: ClassVar[str] = "gas.basis"

    index_leg: str = INDEX_LEG
    futures_leg: str = FUTURES_LEG
    futures_rule: FuturesPriceRule | None = None

    def _check(self) -> None:
        index, futures = self._legs((self.index_leg, self.futures_leg))
        if index is futures or not {index, futures} <= set(self.floating_legs):
            self._fail("a gas basis swap has a distinct floating index leg and futures leg")
        self._require_single_fixing("A gas basis swap", (index, futures))
        if self.futures_rule is not None:
            ids = {b.benchmark_id for b in futures.benchmarks}
            if self.futures_rule.benchmark_id not in ids:
                self._fail(f"the futures rule pins {self.futures_rule.benchmark_id}, which leg {futures.leg_id} "
                           "does not price")

    def fixing_windows(self, accrual_start: date, accrual_end: date) -> dict[str, tuple[date, date]]:
        """Each leg's fixing window for one period: they differ when the futures leg fixes before the month."""
        return {str(leg.leg_id): leg.price_rule.fixing_window(accrual_start, accrual_end)
                for leg in self._legs((self.index_leg, self.futures_leg))}


@dataclass(frozen=True, slots=True, kw_only=True)
class DailyIndexSwap(SectorSwap):
    """A swing or daily index swap: the floating price fixes on every gas day."""

    sector: ClassVar[str] = "gas.daily_index"

    def _check(self) -> None:
        legs = self._require_floating("A daily index swap")
        for leg in legs:
            if not _is_gas_day(leg):
                self._fail(f"leg {leg.leg_id} fixes daily over gas days; state the gas-day boundary")
            if frequency_of(leg) is not ScheduleFrequency.DAILY and leg.price_rule.averaging is None:
                self._fail(f"leg {leg.leg_id} must settle each gas day or average the daily fixings")


@dataclass(frozen=True, slots=True, kw_only=True)
class OilLinkedGasSwap(SectorSwap):
    """Oil-linked gas or LNG: a lagged oil average with slopes, thresholds, floors and caps.

    ``lag`` is the contract's ``window-lag-hold`` notation; every oil-indexed
    leg or formula component must use exactly those terms.
    """

    sector: ClassVar[str] = "gas.oil_linked"

    lag: LaggedAverage

    def _check(self) -> None:
        if not isinstance(self.lag, LaggedAverage):
            self._fail("lag is a LaggedAverage, e.g. LaggedAverage.parse('6-1-3')")
        wanted = self.lag.rule_terms()
        legs = self._require_floating("An oil-linked swap")
        for leg in legs:
            rule = leg.price_rule
            parts = rule.formula.components if rule.formula is not None else (rule,)
            for part in parts:
                found = {"lag_months": part.lag_months, "window_months": part.window_months,
                         "hold_months": part.hold_months, "hold_anchor_month": part.hold_anchor_month}
                if found != wanted:
                    self._fail(f"leg {leg.leg_id} does not use the {self.lag.notation} lagged average")
        self._require_averaging("An oil-linked swap")
        for leg in self._legs(None):
            if not leg.quantity_rule.monetary and unit_dimension(leg.quantity_rule.unit) != "energy":
                self._fail(f"leg {leg.leg_id} measures gas in {leg.quantity_rule.unit}, not an energy unit")


@dataclass(frozen=True, slots=True, kw_only=True)
class HubSpreadSwap(SectorSwap):
    """Two hubs, possibly in different currencies and energy units, with matched pricing."""

    sector: ClassVar[str] = "gas.hub_spread"

    first_hub: str
    second_hub: str

    def _check(self) -> None:
        first, second = text(self.first_hub, "first_hub"), text(self.second_hub, "second_hub")
        if first == second:
            self._fail("a hub spread prices two different hubs")
        self._require_benchmarks({"first hub": first, "second hub": second})
        self._require_dimension("A hub spread", "energy")
        self._require_price_conversion("A hub spread")
        self._require_common_pricing("A hub spread")


def gas_basis_swap(*, instrument_id: str, specification, trade_date: date, effective_date: date,
                   termination_date: date, commodity, index_benchmark, futures_benchmark, currency: str,
                   schedule: LegSchedule, quantity_rule: LegQuantityRule, spread=0,
                   futures_lag_months: int = 1, index_fixing_day: str = "first",
                   index_receiver=PartyRole.RECEIVER, index_payer=PartyRole.PAYER,
                   rounding: LegRounding | None = None, futures_rule: FuturesPriceRule | None = None,
                   **options) -> GasBasisSwap:
    """A hub index against the delivery month's futures settlement.

    The futures leg fixes once on the last day of its window, which by
    default is the month before delivery (``futures_lag_months=1``); the
    index leg fixes once, on the first day of the delivery month by default.
    ``spread`` is added to the futures leg price (index vs futures + spread).
    """
    unit = quantity_rule.unit
    index = build_leg(leg_id=INDEX_LEG, payer=index_payer, receiver=index_receiver,
                      rule=floating_rule(currency=currency, benchmarks=(index_benchmark,), unit=unit,
                                         fixing_day=index_fixing_day),
                      quantity_rule=quantity_rule, schedule=schedule, currency=currency, commodity=commodity,
                      rounding=rounding)
    futures = build_leg(leg_id=FUTURES_LEG, payer=index_receiver, receiver=index_payer,
                        rule=floating_rule(currency=currency, benchmarks=(futures_benchmark,), unit=unit,
                                           differential=spread, lag_months=futures_lag_months, fixing_day="last"),
                        quantity_rule=quantity_rule, schedule=schedule, currency=currency, commodity=commodity,
                        rounding=rounding)
    swap = build_swap(instrument_id=instrument_id, specification=specification, trade_date=trade_date,
                      effective_date=effective_date, termination_date=termination_date, legs=(index, futures),
                      options=options)
    return GasBasisSwap(swap=swap, futures_rule=futures_rule)


def oil_linked_gas_swap(*, instrument_id: str, specification, trade_date: date, effective_date: date,
                        termination_date: date, commodity, oil_benchmark, lag: str | LaggedAverage, slope,
                        currency: str, schedule: LegSchedule, quantity_rule: LegQuantityRule, fixed_price,
                        constant=0, bands=(), floor=None, cap=None, averaging="arithmetic_mean",
                        price_unit: str | None = None, fixed_payer=PartyRole.FIXED_PAYER,
                        formula_payer=PartyRole.FLOATING_PAYER, rounding: LegRounding | None = None,
                        **options) -> OilLinkedGasSwap:
    """A fixed gas price against ``slope x lagged oil average + constant``.

    ``bands`` are :class:`SlopeBand` thresholds where the slope changes;
    ``floor`` and ``cap`` apply to the oil average in its own units. The
    slope is the contract coefficient that turns an oil price into a gas
    price; it is not a unit conversion.
    """
    lag = lag if isinstance(lag, LaggedAverage) else LaggedAverage.parse(lag)
    unit = quantity_rule.unit
    component = FormulaComponent(benchmark=oil_benchmark, averaging=averaging, slope=decimal(slope, "slope"),
                                 bands=tuple(b if isinstance(b, SlopeBand) else SlopeBand(**b) for b in bands),
                                 floor=None if floor is None else decimal(floor, "floor"),
                                 cap=None if cap is None else decimal(cap, "cap"), **lag.rule_terms())
    definition = FormulaDefinition(formula_id=f"{instrument_id}-OIL-LINK",
                                   components=(component,), constant=decimal(constant, "constant", allow_negative=True),
                                   description=f"{slope} x {oil_benchmark.benchmark_id} {lag.notation} + {constant}")
    formula = build_leg(leg_id=FORMULA_LEG, payer=formula_payer, receiver=fixed_payer,
                        rule=formula_rule(currency=currency, formula=definition, unit=price_unit or unit),
                        quantity_rule=quantity_rule, schedule=schedule, currency=currency, commodity=commodity,
                        rounding=rounding)
    fixed = build_leg(leg_id=FIXED_LEG, payer=fixed_payer, receiver=formula_payer,
                      rule=fixed_rule(currency=currency, price=Decimal(str(fixed_price)), unit=price_unit or unit),
                      quantity_rule=quantity_rule, schedule=schedule, currency=currency, commodity=commodity,
                      rounding=rounding)
    swap = build_swap(instrument_id=instrument_id, specification=specification, trade_date=trade_date,
                      effective_date=effective_date, termination_date=termination_date, legs=(fixed, formula),
                      options=options)
    return OilLinkedGasSwap(swap=swap, lag=lag)
