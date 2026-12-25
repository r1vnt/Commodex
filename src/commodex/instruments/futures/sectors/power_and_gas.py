"""Electricity and natural gas futures.

Both deliver through a period, so both wrap a contract carrying the generic
:class:`DeliveryPeriodRules`. Hours and gas days are counted in the
contract's own timezone, so daylight-saving days have 23 or 25 hours.

Peak and off-peak hours, the gas-day start and the hub are configuration:
no market's definition is built in.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ...base.references import BenchmarkReference
from ..contracts.delivery_period import DeliveryPeriodRules
from ..enums import ContractVariant, DifferentialBasis
from ..exceptions import FuturesValidationError, InvalidFuturesPriceError
from ..expiry.cascading import CascadeMap, CascadePlan, CascadeRule, plan_cascade
from ..types import exact_decimal
from .common import SectorContract, text

__all__ = [
    "DaylightSavingDay",
    "GasFuture",
    "LoadProfile",
    "PowerFuture",
    "hours_by_maturity",
]

_DAY = timedelta(days=1)


def _period_rules(contract: SectorContract) -> DeliveryPeriodRules:
    rules = contract.contract.variant(ContractVariant.DELIVERY_PERIOD)
    if rules is None:
        contract._fail("a period-delivery contract carries delivery-period rules")
    return rules


def _period(contract: SectorContract) -> tuple[date, date]:
    terms = contract.contract.delivery_terms
    if terms is not None and terms.delivery_start is not None:
        return terms.delivery_start, terms.delivery_end
    return contract.contract.maturity.start, contract.contract.maturity.end


def _day_bounds(day: date, start_hour: int, zone: ZoneInfo) -> tuple[datetime, datetime]:
    nxt = day + _DAY
    begin = datetime(day.year, day.month, day.day, start_hour, tzinfo=zone).astimezone(UTC)
    end = datetime(nxt.year, nxt.month, nxt.day, start_hour, tzinfo=zone).astimezone(UTC)
    return begin, end


@dataclass(frozen=True, slots=True, kw_only=True)
class DaylightSavingDay:
    day: date
    hours: int  # 23 when clocks go forward, 25 when they go back


# -- electricity ----------------------------------------------------------------

class LoadProfile(StrEnum):
    BASE = "base"
    PEAK = "peak"
    OFF_PEAK = "off_peak"
    CUSTOM = "custom"


@dataclass(frozen=True, slots=True, kw_only=True)
class PowerFuture(SectorContract):
    """Electricity: base or peak delivery, hours by maturity, negative prices and cascading.

    The hours a peak contract delivers are the contract's own delivery shape;
    ``load_source`` names the market rule that defines them. Negative prices
    are allowed unless ``negative_prices`` is False.
    """

    sector: ClassVar[str] = "electricity"

    load: LoadProfile
    load_source: str = ""
    negative_prices: bool = True
    cascade: CascadeMap | CascadeRule | None = None

    def _check(self) -> None:
        object.__setattr__(self, "load", LoadProfile(self.load))
        rules = _period_rules(self)
        if rules.interval != "hour":
            self._fail("an electricity contract delivers hourly")
        if (self.load is LoadProfile.BASE) != rules.shape.is_baseload:
            self._fail(f"a {self.load.value} contract has "
                       + ("a baseload shape" if self.load is LoadProfile.BASE else "a shaped (non-baseload) profile"))
        if self.load is not LoadProfile.BASE and not self.load_source.strip():
            self._fail(f"{self.load.value} hours are market-specific; name the rule that defines them")
        floor = self.contract.price_limits.floor if self.contract.price_limits else None
        if self.negative_prices and floor is not None and floor >= 0:
            self._fail(f"the price floor of {floor} forbids the negative prices the contract allows")
        if self.cascade is not None and not isinstance(self.cascade, CascadeMap | CascadeRule):
            self._fail("cascade is a CascadeMap or CascadeRule")

    @property
    def rules(self) -> DeliveryPeriodRules:
        return _period_rules(self)

    @property
    def delivery_period(self) -> tuple[date, date]:
        return _period(self)

    def hours(self) -> int:
        """Delivery hours of this maturity, counted in local time (daylight-saving days included)."""
        return self.rules.intervals(*self.delivery_period)

    def quantity(self) -> Decimal:
        """Energy one contract delivers over its period, in the rules' quantity unit."""
        return self.rules.quantity(*self.delivery_period)

    def daylight_saving_days(self) -> tuple[DaylightSavingDay, ...]:
        """Days in the delivery period whose local length is not 24 hours."""
        rules, (start, end) = self.rules, self.delivery_period
        zone = ZoneInfo(rules.timezone)
        found = []
        day = start
        while day <= end:
            begin, finish = _day_bounds(day, rules.day_start_hour, zone)
            hours = int((finish - begin).total_seconds() // 3600)
            if hours != 24:
                found.append(DaylightSavingDay(day=day, hours=hours))
            day += _DAY
        return tuple(found)

    def check_price(self, price) -> Decimal:
        price = exact_decimal(price, "price")
        if price < 0 and not self.negative_prices:
            raise InvalidFuturesPriceError(f"{self.instrument_id} does not allow negative prices ({price})")
        return price

    def plan_cascade(self, **kwargs) -> CascadePlan:
        """The contracts this one cascades into at expiry, under its stated cascade map."""
        if self.cascade is None:
            raise FuturesValidationError(f"{self.instrument_id} states no cascade; it settles at expiry")
        return plan_cascade(self.contract, self.cascade, **kwargs)


def hours_by_maturity(contracts: Iterable[PowerFuture]) -> dict[str, int]:
    """Delivery hours of each maturity, keyed by instrument id."""
    return {c.instrument_id: c.hours() for c in contracts}


# -- natural gas ----------------------------------------------------------------

@dataclass(frozen=True, slots=True, kw_only=True)
class GasFuture(SectorContract):
    """Natural gas: ratable delivery through the month, gas-day boundaries and hub basis contracts.

    A hub basis contract is a differential contract on location; it names
    the benchmark hub it is quoted against.
    """

    sector: ClassVar[str] = "natural gas"

    hub: str
    gas_day_start_hour: int
    timezone: str
    basis_benchmark: BenchmarkReference | None = None

    def _check(self) -> None:
        object.__setattr__(self, "hub", text(self.hub, "hub"))
        if type(self.gas_day_start_hour) is not int or not 0 <= self.gas_day_start_hour <= 23:
            self._fail("gas_day_start_hour is 0 to 23")
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            self._fail(f"unknown timezone {self.timezone!r}")
        self._require_known_locations((self.hub,), "hub")
        rules = self.contract.variant(ContractVariant.DELIVERY_PERIOD)
        if self.deliverable and rules is None:
            self._fail("physical gas delivers ratably through the period; it needs delivery-period rules")
        if rules is not None:
            if rules.interval != "day":
                self._fail("gas is delivered ratably by gas day (a daily rate)")
            if rules.day_start_hour != self.gas_day_start_hour or rules.timezone != self.timezone:
                self._fail("the delivery rules' day start and timezone must match the gas day")
        differential = self.contract.variant(ContractVariant.DIFFERENTIAL)
        is_basis = differential is not None and differential.basis is DifferentialBasis.LOCATION
        if is_basis and self.basis_benchmark is None:
            self._fail("a hub basis contract names the benchmark hub it is quoted against")
        if self.basis_benchmark is not None and not is_basis:
            self._fail("only a location differential contract has a basis benchmark")

    @property
    def is_basis(self) -> bool:
        return self.basis_benchmark is not None

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def gas_day(self, moment: datetime) -> date:
        """The gas day ``moment`` falls in."""
        if moment.tzinfo is None:
            raise FuturesValidationError("moment must be timezone-aware")
        local = moment.astimezone(self.zone)
        day = local.date()
        return day - _DAY if local.hour < self.gas_day_start_hour else day

    def gas_day_bounds(self, day: date) -> tuple[datetime, datetime]:
        """Start and end (UTC) of gas day ``day``; 23 or 25 hours on clock-change days."""
        return _day_bounds(day, self.gas_day_start_hour, self.zone)

    def ratable_schedule(self) -> tuple[tuple[date, Decimal], ...]:
        """(gas day, quantity) for every delivery day of one contract."""
        rules = self.contract.variant(ContractVariant.DELIVERY_PERIOD)
        if rules is None:
            raise FuturesValidationError(f"{self.instrument_id} is not delivered ratably")
        start, end = _period(self)
        days = []
        day = start
        while day <= end:
            if rules.shape.delivers_on(day):
                days.append((day, rules.rate))
            day += _DAY
        return tuple(days)
