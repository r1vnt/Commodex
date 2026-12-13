"""Monetary change for an explicit linear movement, with no valuation assumptions."""

from dataclasses import dataclass
from decimal import Decimal

from ....core.conventions.quotation import derive_tick_value
from .price_units import PriceUnit
from .tick_size import get_applicable_tick, is_valid_tick_price, next_valid_price, previous_valid_price
from .tick_tables import TickTable
from .types import QuotationSpecification
from .validation import decimal, positive


def _quantity(quantity, rate, hours, delivery_period, unit):
    """Plain numbers are in denominator units or denominator units per hour."""
    if rate is None:
        if quantity is None or hours is not None or delivery_period is not None:
            raise ValueError("Supply a fixed quantity or a rate and duration")
    else:
        if quantity is not None or (hours is None) == (delivery_period is None):
            raise ValueError("Rate requires exactly one eligible duration or delivery period")
        if delivery_period is not None:
            from ....core.conventions.day_count import count_delivery_hours

            hours = count_delivery_hours(delivery_period)
        duration = decimal(hours, "hours")
        if duration < 0:
            raise ValueError("Duration cannot be negative")
        if hasattr(rate, "units"):
            from ....core.units import Q_

            quantity = rate * Q_(duration, "hour")
        else:
            quantity = positive(rate, "rate") * duration
    if hasattr(quantity, "units"):
        from ....core.units.registry import validate_registry_quantity

        validate_registry_quantity(quantity)
        # Cancel the physical denominator in Core before applying commercial scaling.
        token = {"USc": "USD_cent", "GBp": "GBP_penny"}.get(unit.scale.quote_currency, unit.currency)
        quantity = (quantity * unit.unit).to(token).magnitude
        quantity = Decimal(str(quantity))
    value = decimal(quantity, "quantity")
    if value < 0 or value == 0 and rate is None:
        raise ValueError("Quantity must be positive")
    return value


def calculate_tick_value(
    specification, quantity=None, *, price=None, context=None, rate=None,
    hours=None, delivery_period=None, contracts=1, multiplier=None, price_scale=None,
    target_currency=None, fx_rates=None, direction=1,
) -> Decimal:
    """Positive value of one move. At table boundaries use the actual adjacent price.

    Pass a Core quantity for dimensional conversion or a number in quoted units.
    An explicit scale replaces the inferred display scale. FX pairs are BASE/QUOTE.
    """
    if type(direction) is not int or direction not in (-1, 1):
        raise ValueError("direction must be 1 or -1")
    if isinstance(specification, QuotationSpecification):
        price_scale = price_scale or specification.scale
        specification = specification.tick_size
    rule = get_applicable_tick(specification, price, context=context)
    step = rule.increment
    if step is None:
        raise ValueError("An unrestricted grid has no monetary tick")
    if price is not None:
        if not is_valid_tick_price(price, specification, context=context):
            raise ValueError("Tick movement requires a valid starting price")
        if isinstance(specification, TickTable):
            adjacent = next_valid_price if direction == 1 else previous_valid_price
            step = abs(adjacent(price, specification, context=context) - price)
    unit = PriceUnit(rule.quotation_unit, rule.currency)
    if unit.quotation_unit in ("points", "index points", "basis points"):
        if multiplier is None and price_scale is None:
            raise ValueError("A points quotation requires a contractual multiplier or monetary scale")
    scale = price_scale or unit.scale
    if scale.major_currency not in (None, rule.currency):
        raise ValueError("Tick value currency and scale disagree")
    size = _quantity(quantity, rate, hours, delivery_period, unit)
    factor = positive(contracts, "contracts")
    if multiplier is not None:
        factor *= positive(multiplier, "multiplier")
    value = derive_tick_value(step, size, price_scale=scale) * factor if size else Decimal(0)
    if target_currency is not None and target_currency != rule.currency:
        from ....core.units.conversions import triangulate_fx_rate

        if not fx_rates:
            raise ValueError("Currency conversion requires FX rates")
        value *= triangulate_fx_rate(fx_rates, rule.currency, target_currency)
    return value


@dataclass(frozen=True, slots=True)
class TickValueLeg:
    """An explicitly specified signed number of single-leg movements."""

    value: Decimal
    currency: str
    weight: Decimal

    def __post_init__(self):
        from ....core.units.currencies import parse_currency

        object.__setattr__(self, "currency", parse_currency(self.currency).code)
        object.__setattr__(self, "value", decimal(self.value, "value"))
        object.__setattr__(self, "weight", decimal(self.weight, "weight"))
        if self.value < 0 or not self.weight:
            raise ValueError("Expected nonnegative tick value and nonzero leg weight")


def multi_leg_tick_value(legs, *, target_currency, fx_rates=None) -> Decimal:
    """Signed net change for caller-defined simultaneous movements."""
    from ....core.units.conversions import triangulate_fx_rate

    legs = tuple(legs)
    if len(legs) < 2 or not all(isinstance(leg, TickValueLeg) for leg in legs):
        raise ValueError("Supply at least two explicit tick-value legs")
    return sum(
        leg.value * leg.weight * triangulate_fx_rate(fx_rates or {}, leg.currency, target_currency)
        for leg in legs
    )
