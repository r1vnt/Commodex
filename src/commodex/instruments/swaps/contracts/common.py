"""Shared helpers for the swap contract builders.

The builders in this package only assemble validated ``SwapLeg`` and
``SwapInstrument`` records. They hold no pricing logic of their own: every
amount still comes from the leg evaluators, one leg and one period at a time.

``settlements_by_payment_date`` is a read-only view for one party. It groups
the gross leg amounts that fall due on the same date in the same currency and
reports their net. A group with any unresolved amount has no net: it is held
back, never reported as the sum of the amounts that happen to be known.
Agreement-level netting, with parties and netting sets, belongs to
``swaps/settlement/netting.py``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from ...base.parties import PartyRole
from ..base import SwapInstrument, SwapLeg
from ..conventions import SwapConventions
from ..enums import AmountStatus
from ..exceptions import InvalidSwapContractError
from ..legs.base import LegInputs, LegPeriodAmount, combine_status, evaluate_period
from ..pricing.common_pricing import pricing_inputs
from ..pricing.rounding import net_amount
from ..types import (
    LegPriceRule,
    LegQuantityRule,
    LegRounding,
    LegSchedule,
    currency_minor_digits,
)

__all__ = [
    "PaymentDateSettlement",
    "build_leg",
    "build_swap",
    "constant_quantity",
    "settlements_by_payment_date",
]

_SWAP_FIELDS = frozenset({
    "settlement_terms", "conventions", "fees", "features", "collateral_terms", "market_reference", "product_id",
    "metadata", "version",
})


def constant_quantity(quantity, unit: str) -> LegQuantityRule:
    """The same quantity in every period."""
    return LegQuantityRule(kind="constant", unit=unit, quantity=quantity)


def build_leg(*, leg_id: str, payer, receiver, rule: LegPriceRule, quantity_rule: LegQuantityRule,
              schedule: LegSchedule, currency: str, commodity=None, rounding: LegRounding | None = None,
              description: str | None = None) -> SwapLeg:
    """One leg, with the default rounding when none is given."""
    return SwapLeg(leg_id=leg_id, payer=PartyRole(payer), receiver=PartyRole(receiver), commodity=commodity,
                   price_rule=rule, quantity_rule=quantity_rule, schedule=schedule, payment_currency=currency,
                   rounding=rounding or LegRounding(), description=description)


def build_swap(*, instrument_id: str, specification, trade_date: date, effective_date: date, termination_date: date,
               legs, options: Mapping[str, object], common_pricing=None) -> SwapInstrument:
    """A swap from its legs plus any of the instrument's optional fields in ``options``.

    ``common_pricing`` sets the conventions' common pricing term; it is
    required when the swap averages more than one benchmark.
    """
    unknown = sorted(set(options) - _SWAP_FIELDS)
    if unknown:
        raise InvalidSwapContractError(f"Unknown swap fields: {', '.join(unknown)}")
    if common_pricing is not None:
        options = {**options, "conventions": replace(options.get("conventions") or SwapConventions(),
                                                     common_pricing=common_pricing)}
    return SwapInstrument(instrument_id=instrument_id, specification=specification, trade_date=trade_date,
                          effective_date=effective_date, termination_date=termination_date, legs=tuple(legs),
                          **options)


@dataclass(frozen=True, slots=True, kw_only=True)
class PaymentDateSettlement:
    """The gross amounts due on one date in one currency, from one party's point of view.

    ``net`` is positive when the party receives. It is None while any amount
    in the group is unresolved, so a missing fixing never turns into a payable
    gross amount. A provisional amount gives a provisional net.
    """

    payment_date: date
    currency: str
    party: PartyRole
    amounts: tuple[LegPeriodAmount, ...]
    net: Decimal | None
    status: AmountStatus
    missing: tuple[str, ...] = ()

    @property
    def gross_received(self) -> Decimal | None:
        """The sum of the amounts the party receives (None while any amount is unknown)."""
        return self._side(received=True)

    @property
    def gross_paid(self) -> Decimal | None:
        """The sum of the amounts the party pays, as a positive number."""
        return self._side(received=False)

    def _side(self, *, received: bool) -> Decimal | None:
        values = [a.signed_for(self.party) for a in self.amounts]
        if any(v is None for v in values):
            return None
        return sum((abs(v) for v in values if v != 0 and (v > 0) == received), Decimal(0))


def _net_places(instrument, currency: str) -> int:
    """Decimal places of a net amount in ``currency``: the legs' stated amount places if they agree."""
    stated = {leg.rounding.places_for(currency) for leg in instrument.legs if str(leg.payment_currency) == currency}
    return stated.pop() if len(stated) == 1 else currency_minor_digits(currency)


def settlements_by_payment_date(instrument: SwapInstrument, party, inputs: LegInputs | None = None, *,
                                calendar=None) -> tuple[PaymentDateSettlement, ...]:
    """Every leg period of ``instrument`` grouped by payment date and payment currency, for ``party``."""
    party = PartyRole(party)
    if party not in instrument.roles:
        raise InvalidSwapContractError(f"{party} is not a party to swap {instrument.instrument_id}")
    inputs = pricing_inputs(instrument, inputs or LegInputs())
    groups: dict[tuple[date, str], list[LegPeriodAmount]] = {}
    for leg in instrument.legs:
        fx = (instrument.settlement_terms.fx_for(leg.price_rule.price_currency, leg.payment_currency)
              if leg.converted else None)
        for period in instrument.periods(leg.leg_id, calendar=calendar):
            amount = evaluate_period(leg, period, inputs, fx=fx)
            groups.setdefault((period.payment_date, str(leg.payment_currency)), []).append(amount)
    result = []
    for (day, currency), amounts in sorted(groups.items()):
        status = combine_status(a.status for a in amounts)
        held = status in (AmountStatus.UNRESOLVED, AmountStatus.CONTINGENT)
        net = None
        if not held:
            places = _net_places(instrument, currency)
            net = net_amount(
                [(a.unrounded_amount if party is a.receiver else -a.unrounded_amount) for a in amounts],
                [a.signed_for(party) for a in amounts],
                rule=instrument.settlement_terms.net_rounding, places=places)
        missing = tuple(dict.fromkeys(m for a in amounts for m in a.missing))
        result.append(PaymentDateSettlement(payment_date=day, currency=currency, party=party, amounts=tuple(amounts),
                                            net=net, status=status, missing=missing))
    return tuple(result)
