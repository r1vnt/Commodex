"""Delivery-period futures: contracts delivering through a period, such as power and gas.

The contract is a delivery *rate* (1 MW, 1,000 therms per day) held through
every qualifying interval of the maturity period, so the quantity of one
contract differs between maturities: a baseload power month in a German
March has 743 hours because of the clock change. The product states the rate
and the delivery shape; each listed maturity's contract size is the rate
times its own qualifying intervals, counted in the market's local time.

Peak and other shapes are market configurations supplied by the caller; no
universal peak definition is assumed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import ClassVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..base import FuturesProduct
from ..enums import ContractVariant, DeliveryStyle
from ..exceptions import FuturesValidationError, InvalidFuturesContractError
from ..terms import ContractVariantTerms
from ..types import exact_decimal

__all__ = ["DeliveryPeriodRules", "DeliveryShape", "delivery_period_product"]

_HOUR = timedelta(hours=1)
_DAY = timedelta(days=1)


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryShape:
    """Which intervals of a period deliver.

    ``hours`` are local clock hours (0-23, the hour an interval starts) and
    ``weekdays`` are Monday=0 … Sunday=6; ``excluded_dates`` removes
    holidays where the market's definition does. A clock hour repeated when
    the clocks go back counts twice; one skipped when they go forward does
    not count.
    """

    name: str
    hours: frozenset[int] = frozenset(range(24))
    weekdays: frozenset[int] = frozenset(range(7))
    excluded_dates: tuple[date, ...] = ()

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise FuturesValidationError("A delivery shape has a name")
        hours, days = frozenset(self.hours), frozenset(self.weekdays)
        if not hours or not hours <= frozenset(range(24)):
            raise FuturesValidationError("Shape hours are clock hours 0 to 23")
        if not days or not days <= frozenset(range(7)):
            raise FuturesValidationError("Shape weekdays are 0 (Monday) to 6 (Sunday)")
        excluded = tuple(sorted(set(self.excluded_dates)))
        if any(type(d) is not date for d in excluded):
            raise FuturesValidationError("Excluded dates are dates")
        object.__setattr__(self, "hours", hours)
        object.__setattr__(self, "weekdays", days)
        object.__setattr__(self, "excluded_dates", excluded)

    @classmethod
    def baseload(cls) -> DeliveryShape:
        """Every hour of every day."""
        return cls(name="baseload")

    @property
    def is_baseload(self) -> bool:
        return len(self.hours) == 24 and len(self.weekdays) == 7 and not self.excluded_dates

    def delivers_on(self, day: date) -> bool:
        return day.weekday() in self.weekdays and day not in self.excluded_dates


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryPeriodRules(ContractVariantTerms):
    """Delivery at a constant rate through each qualifying interval of the period.

    ``rate`` is per ``interval`` (``hour`` for power, ``day`` for gas), in
    ``rate_unit`` (MW, therm/day); ``quantity_unit`` is the delivered unit
    (MWh, therm) whose quantity is ``rate`` per interval. ``timezone`` is the
    market's clock; ``day_start_hour`` shifts the delivery day (a 06:00 gas
    day), which matters when counting hours.
    """

    variant: ClassVar[ContractVariant] = ContractVariant.DELIVERY_PERIOD
    excludes: ClassVar[frozenset[ContractVariant]] = frozenset({ContractVariant.DAILY_PROMPT})

    rate: Decimal
    rate_unit: str
    interval: str
    quantity_unit: str
    timezone: str
    shape: DeliveryShape = field(default_factory=DeliveryShape.baseload)
    day_start_hour: int = 0

    def __post_init__(self):
        object.__setattr__(self, "rate", exact_decimal(self.rate, "rate", positive=True, allow_zero=False))
        for name in ("rate_unit", "quantity_unit", "timezone"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise FuturesValidationError(f"{name} is required")
        if self.interval not in ("hour", "day"):
            raise FuturesValidationError("interval is 'hour' or 'day'")
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise FuturesValidationError(f"Unknown timezone {self.timezone!r}") from error
        if not isinstance(self.shape, DeliveryShape):
            raise FuturesValidationError("shape is a DeliveryShape")
        if type(self.day_start_hour) is not int or not 0 <= self.day_start_hour <= 23:
            raise FuturesValidationError("day_start_hour is 0 to 23")
        if self.interval == "day" and len(self.shape.hours) != 24:
            raise FuturesValidationError("A daily-rate contract delivers whole days; shape it by weekday instead")

    def intervals(self, start: date, end: date) -> int:
        """Qualifying intervals from ``start`` to ``end`` (inclusive delivery days)."""
        if end < start:
            raise FuturesValidationError("A delivery period cannot end before it starts")
        days = [start + _DAY * i for i in range((end - start).days + 1)]
        days = [d for d in days if self.shape.delivers_on(d)]
        if self.interval == "day":
            return len(days)
        zone = ZoneInfo(self.timezone)
        count = 0
        for day in days:
            begin = datetime(day.year, day.month, day.day, self.day_start_hour, tzinfo=zone).astimezone(UTC)
            nxt = day + _DAY
            finish = datetime(nxt.year, nxt.month, nxt.day, self.day_start_hour, tzinfo=zone).astimezone(UTC)
            moment = begin
            while moment < finish:
                if moment.astimezone(zone).hour in self.shape.hours:
                    count += 1
                moment += _HOUR
        return count

    def quantity(self, start: date, end: date) -> Decimal:
        """Quantity delivered by one contract over the period, in ``quantity_unit``."""
        return self.rate * self.intervals(start, end)

    def _period(self, instrument_or_maturity):
        delivery = getattr(instrument_or_maturity, "delivery_terms", None)
        if delivery is not None and delivery.delivery_start is not None:
            return delivery.delivery_start, delivery.delivery_end
        maturity = getattr(instrument_or_maturity, "maturity", instrument_or_maturity)
        return maturity.start, maturity.end

    def check_product(self, product) -> None:
        _check_style(product.delivery_terms)
        if product.economics.size_unit != self.quantity_unit:
            raise InvalidFuturesContractError(
                f"The product's size unit {product.economics.size_unit} is not the delivered unit {self.quantity_unit}")

    def check(self, instrument) -> None:
        _check_style(instrument.delivery_terms)
        start, end = self._period(instrument)
        expected = self.quantity(start, end)
        economics = instrument.economics
        if economics.size_unit != self.quantity_unit or economics.contract_size != expected:
            raise InvalidFuturesContractError(
                f"{instrument.instrument_id} delivers {expected} {self.quantity_unit} "
                f"({self.rate} {self.rate_unit} × {self.intervals(start, end)} {self.interval}s), "
                f"not {economics.contract_size} {economics.size_unit}")

    def specialise(self, product, maturity, terms: dict) -> dict:
        delivery = terms.get("delivery_terms")
        if delivery is not None and delivery.delivery_start is not None:
            start, end = delivery.delivery_start, delivery.delivery_end
        else:
            start, end = maturity.start, maturity.end
        economics = terms["economics"].with_contract_size(self.quantity(start, end))
        return {**terms, "economics": economics}


def _check_style(delivery) -> None:
    if delivery is not None and delivery.delivery_style is not DeliveryStyle.FULL_PERIOD:
        raise InvalidFuturesContractError("A delivery-period contract delivers through the full period")


def delivery_period_product(*, product_id, specification, commodity, market_reference, economics,
                            settlement_terms, rules: DeliveryPeriodRules, delivery_terms=None, extra_variants=(),
                            **product_terms) -> FuturesProduct:
    """A delivery-period product.

    ``economics.contract_size`` at product level is the quantity of one
    interval (the rate); each listed maturity's size is recalculated from
    its period. Physically delivered products pass full-period
    ``delivery_terms`` without a window.
    """
    if economics.contract_size != rules.rate:
        raise FuturesValidationError("At product level the contract size is the quantity of one interval (the rate)")
    return FuturesProduct(product_id=product_id, specification=specification, commodity=commodity,
                          market_reference=market_reference, economics=economics, settlement_terms=settlement_terms,
                          delivery_terms=delivery_terms, variants=(rules, *extra_variants), **product_terms)
