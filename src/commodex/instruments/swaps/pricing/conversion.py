"""Conversions: price unit, then quantity unit, then currency, each recorded with its factor.

A price quoted per barrel applied to a quantity in MMBtu needs a heat
content; one quoted per barrel applied to tonnes needs a density. Those are
contractual factors and must be stated with their source
(:class:`~commodex.instruments.base.support.physical.PhysicalFactor`). A pure
unit change (barrels to gallons) is exact and needs nothing.

The order is fixed: convert the price unit, then the quantity unit, then the
currency. Every step is kept as a :class:`ConversionStep`, so an amount can
be traced back to the published price.

FX may be applied to each daily fixing or to the period average
(:class:`~commodex.instruments.swaps.enums.FxApplication`). With a varying
FX rate the two give different results, so the swap's FX terms state which.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ...base.support.physical import PhysicalFactor, convert_quantity
from ..exceptions import InvalidSwapPriceRuleError

__all__ = [
    "ConversionKind",
    "ConversionResult",
    "ConversionStep",
    "convert_in_order",
    "daily_converted",
    "price_unit_factor",
    "split_price_unit",
]


class ConversionKind(StrEnum):
    PRICE_UNIT = "price_unit"
    QUANTITY_UNIT = "quantity_unit"
    CURRENCY = "currency"


_ORDER = {ConversionKind.PRICE_UNIT: 0, ConversionKind.QUANTITY_UNIT: 1, ConversionKind.CURRENCY: 2}


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversionStep:
    """One recorded conversion: what was converted, by which factor, on whose authority."""

    kind: ConversionKind
    source: str
    target: str
    factor: Decimal
    basis: str  # "unit definition", a contract clause, or an FX fixing
    exact: bool = True
    detail: tuple[str, ...] = ()
    divide: bool = False  # apply as "/ factor" (keeps a stated factor such as 5.8 MMBtu/bbl exact)

    def apply(self, value: Decimal) -> Decimal:
        return value / self.factor if self.divide else value * self.factor

    def describe(self) -> str:
        sign = "/" if self.divide else "x"
        return f"{self.kind.value} {self.source} -> {self.target}: {sign} {self.factor} ({self.basis})"


def split_price_unit(price_unit: str) -> tuple[str, str]:
    """``"USD/bbl"`` -> ``("USD", "bbl")``."""
    if not isinstance(price_unit, str) or price_unit.count("/") != 1:
        raise InvalidSwapPriceRuleError(f"A price unit is 'currency/unit', such as 'USD/bbl', not {price_unit!r}")
    currency, unit = (part.strip() for part in price_unit.split("/"))
    if not currency or not unit:
        raise InvalidSwapPriceRuleError(f"A price unit is 'currency/unit', such as 'USD/bbl', not {price_unit!r}")
    return currency, unit


def _quantity_step(kind: ConversionKind, quantity_unit: str, target_unit: str,
                   factors: Iterable[PhysicalFactor]) -> ConversionStep:
    """A step multiplying by the ``target_unit`` in one ``quantity_unit``.

    Where the stated factor runs the other way (5.8 MMBtu per bbl when
    converting MMBtu to bbl), the step divides by it instead of multiplying by
    its inexact inverse.
    """
    factors = tuple(factors)
    forward = convert_quantity(Decimal(1), quantity_unit, target_unit, factors, error=InvalidSwapPriceRuleError)
    backward = convert_quantity(Decimal(1), target_unit, quantity_unit, factors, error=InvalidSwapPriceRuleError)
    divide = not forward.exact and backward.exact
    chosen = backward if divide else forward
    physical = len(chosen.steps) > 1
    basis = next((s.split("(", 1)[1].rstrip(")") for s in chosen.steps if "(" in s), "unit definition")
    return ConversionStep(kind=kind, source=quantity_unit, target=target_unit, factor=chosen.value,
                          basis=basis if physical else "unit definition", exact=chosen.exact,
                          detail=tuple(chosen.steps), divide=divide)


def price_unit_factor(leg) -> ConversionStep | None:
    """The price-unit conversion a leg needs, or None when its price is already per unit of its quantity.

    A leg priced in ``USD/bbl`` with a quantity in ``MMBtu`` multiplies each
    amount by the barrels in one MMBtu, from a stated heat content. The
    currency in the price unit must be the leg's price currency.
    """
    rule = leg.price_rule
    if rule.price_unit is None or leg.quantity_rule.monetary:
        return None
    currency, unit = split_price_unit(rule.price_unit)
    if currency.upper() != str(rule.price_currency).upper():
        raise InvalidSwapPriceRuleError(f"Leg {leg.leg_id} quotes {rule.price_unit} but prices in "
                                        f"{rule.price_currency}")
    quantity_unit = leg.quantity_rule.unit
    if quantity_unit is None or quantity_unit == unit:
        return None
    return _quantity_step(ConversionKind.PRICE_UNIT, quantity_unit, unit, rule.conversion_factors)


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversionResult:
    """A price and quantity after conversion, the amount they give, and every step in order."""

    price: Decimal
    price_unit: str
    quantity: Decimal
    quantity_unit: str
    currency: str
    amount: Decimal
    steps: tuple[ConversionStep, ...]


def convert_in_order(price: Decimal, price_unit: str, quantity: Decimal, quantity_unit: str, *,
                     target_price_unit: str | None = None, target_quantity_unit: str | None = None,
                     fx_rate: Decimal | None = None, target_currency: str | None = None, fx_basis: str = "FX fixing",
                     factors: Sequence[PhysicalFactor] = ()) -> ConversionResult:
    """Convert the price unit, then the quantity unit, then the currency, recording each factor.

    ``target_price_unit`` is the quantity unit the price should be quoted
    per (``"MMBtu"`` turns ``USD/bbl`` into ``USD/MMBtu``).
    ``target_quantity_unit`` restates the quantity. After both, the price must
    be per unit of the quantity. ``fx_rate`` is ``target_currency`` per one
    price currency.
    """
    currency, per = split_price_unit(price_unit)
    steps: list[ConversionStep] = []
    if target_price_unit is not None and target_price_unit != per:
        step = _quantity_step(ConversionKind.PRICE_UNIT, target_price_unit, per, factors)
        price, per = step.apply(price), target_price_unit
        steps.append(step)
    if target_quantity_unit is not None and target_quantity_unit != quantity_unit:
        step = _quantity_step(ConversionKind.QUANTITY_UNIT, quantity_unit, target_quantity_unit, factors)
        quantity, quantity_unit = step.apply(quantity), target_quantity_unit
        steps.append(step)
    if per != quantity_unit:
        raise InvalidSwapPriceRuleError(f"After conversion the price is per {per} but the quantity is in "
                                        f"{quantity_unit}; convert one to the other")
    if (fx_rate is None) != (target_currency is None):
        raise InvalidSwapPriceRuleError("A currency conversion states both the rate and the target currency")
    if fx_rate is not None and target_currency != currency:
        if fx_rate <= 0:
            raise InvalidSwapPriceRuleError("An FX rate is positive")
        steps.append(ConversionStep(kind=ConversionKind.CURRENCY, source=currency, target=target_currency,
                                    factor=fx_rate, basis=fx_basis))
        price, currency = price * fx_rate, target_currency
    assert [_ORDER[s.kind] for s in steps] == sorted(_ORDER[s.kind] for s in steps)
    return ConversionResult(price=price, price_unit=f"{currency}/{per}", quantity=quantity,
                            quantity_unit=quantity_unit, currency=currency, amount=price * quantity,
                            steps=tuple(steps))


def daily_converted(series: Mapping[date, Decimal], rates: Mapping[date, Decimal], *, invert: bool = False,
                    ) -> tuple[dict[date, Decimal], tuple[date, ...]]:
    """Each fixing converted at that day's FX rate, and the fixing days that have no rate.

    ``rates`` are target per one source unit; ``invert`` divides instead,
    for a rate quoted the other way round.
    """
    converted, missing = {}, []
    for day, value in sorted(series.items()):
        rate = rates.get(day)
        if rate is None:
            missing.append(day)
            continue
        if rate <= 0:
            raise InvalidSwapPriceRuleError(f"The FX rate on {day} must be positive")
        converted[day] = value / rate if invert else value * rate
    return converted, tuple(missing)
