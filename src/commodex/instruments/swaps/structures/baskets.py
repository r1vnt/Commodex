"""Basket swaps: several commodities against a fixed price, with fixed weights or fixed volumes.

* Weighted: one floating leg priced at ``sum(w_i x B_i)`` on one basket
  quantity, against a fixed price per basket unit. The weights are
  contractual and carry any unit relationship between the benchmarks.
* Volumes: one floating leg per commodity, each with its own volume and
  unit, against a fixed amount per period. Each leg settles on its own.

Several averaged benchmarks need the common pricing term.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ...base.parties import PartyRole
from ...base.references import BenchmarkReference
from ..base import SwapInstrument
from ..contracts.common import build_leg, build_swap, constant_quantity
from ..enums import ReferenceType
from ..exceptions import InvalidSwapContractError
from ..legs.fixed import fixed_rule
from ..legs.floating import floating_rule
from ..types import LegQuantityRule, LegRounding, LegSchedule
from .processing import leg_commodity

__all__ = [
    "BASKET_LEG",
    "FIXED_LEG",
    "BasketComponent",
    "basket_swap",
]

BASKET_LEG = "BASKET"
FIXED_LEG = "FIXED"


@dataclass(frozen=True, slots=True, kw_only=True)
class BasketComponent:
    """One commodity in a basket: a ``weight`` (weighted basket) or a ``quantity`` and ``unit`` (volume basket)."""

    benchmark: BenchmarkReference
    weight: Decimal | None = None
    quantity: Decimal | None = None
    unit: str | None = None
    commodity: object = None

    def __post_init__(self):
        if (self.weight is None) == (self.quantity is None):
            raise InvalidSwapContractError(f"{self.benchmark.benchmark_id} has a weight or a quantity")
        for name in ("weight", "quantity"):
            value = getattr(self, name)
            if value is not None:
                if isinstance(value, (bool, float)):
                    raise InvalidSwapContractError(f"A basket {name} is exact")
                value = Decimal(str(value))
                if value <= 0:
                    raise InvalidSwapContractError(f"A basket {name} is positive")
                object.__setattr__(self, name, value)
        if self.quantity is not None and not self.unit:
            raise InvalidSwapContractError(f"State the unit of {self.benchmark.benchmark_id}'s volume")


def basket_swap(*, instrument_id: str, specification, trade_date: date, effective_date: date,
                termination_date: date, components: Sequence[BasketComponent], currency: str,
                schedule: LegSchedule, fixed_price, common_pricing, basket_quantity: LegQuantityRule | None = None,
                averaging="arithmetic_mean", basket_receiver=PartyRole.RECEIVER, fixed_receiver=PartyRole.PAYER,
                rounding: LegRounding | None = None, commodity=None, **options) -> SwapInstrument:
    """``basket_receiver`` receives the basket and pays ``fixed_price``.

    Weighted basket: ``fixed_price`` is per basket unit and
    ``basket_quantity`` is required. ``commodity`` names the basket leg's and
    fixed leg's commodity (by default the first component's). Volume basket: ``fixed_price`` is the
    fixed amount for each period, paid as one unit of "basket".
    """
    components = tuple(components)
    if len(components) < 2:
        raise InvalidSwapContractError("A basket holds at least two commodities")
    ids = [c.benchmark.benchmark_id for c in components]
    if len(set(ids)) != len(ids):
        raise InvalidSwapContractError("A benchmark appears twice in the basket")
    weighted = {c.weight is not None for c in components}
    if len(weighted) != 1:
        raise InvalidSwapContractError("A basket uses weights for every commodity, or volumes for every one")
    if common_pricing is None:
        raise InvalidSwapContractError("State whether the basket prices on common days (a required term)")
    holder, other = PartyRole(basket_receiver), PartyRole(fixed_receiver)
    if commodity is None:
        commodity = leg_commodity(components[0].benchmark, components[0].commodity, leg_id=BASKET_LEG)
    legs = []
    if weighted.pop():
        if basket_quantity is None:
            raise InvalidSwapContractError("A weighted basket states its basket quantity")
        rule = floating_rule(currency=currency, benchmarks=[c.benchmark for c in components],
                             weights=[c.weight for c in components], averaging=averaging, unit=basket_quantity.unit,
                             reference_type=ReferenceType.BASKET)
        legs.append(build_leg(leg_id=BASKET_LEG, payer=other, receiver=holder, rule=rule,
                              quantity_rule=basket_quantity, schedule=schedule, currency=currency,
                              commodity=commodity, rounding=rounding))
        fixed_quantity = basket_quantity
    else:
        for c in components:
            rule = floating_rule(currency=currency, benchmarks=[c.benchmark], averaging=averaging, unit=c.unit)
            legs.append(build_leg(leg_id=c.benchmark.benchmark_id, payer=other, receiver=holder, rule=rule,
                                  quantity_rule=constant_quantity(c.quantity, c.unit), schedule=schedule,
                                  currency=currency,
                                  commodity=leg_commodity(c.benchmark, c.commodity, leg_id=c.benchmark.benchmark_id),
                                  rounding=rounding))
        fixed_quantity = constant_quantity(1, "basket")
    legs.append(build_leg(leg_id=FIXED_LEG, payer=holder, receiver=other,
                          rule=fixed_rule(currency=currency, price=fixed_price, unit=fixed_quantity.unit),
                          quantity_rule=fixed_quantity, schedule=schedule, currency=currency, commodity=commodity,
                          rounding=rounding))
    return build_swap(instrument_id=instrument_id, specification=specification, trade_date=trade_date,
                      effective_date=effective_date, termination_date=termination_date, legs=legs, options=options,
                      common_pricing=common_pricing)
