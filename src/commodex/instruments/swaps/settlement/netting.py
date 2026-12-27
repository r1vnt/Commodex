"""Netting groups: which leg amounts pay together, and the single payment each group makes.

A group is keyed by payment date, currency, the two parties and their
netting agreement (or clearing house). Legs with different frequencies that
pay on the same date fall into one group. Permission comes from the swap's
payment method and, when given, a
:class:`~commodex.core.conventions.settlement.netting.NettingConvention`
checked by its own eligibility rules.

* A group is payable only when every leg amount in it is determined.
* An unresolved group reports its known gross amounts as information, never as
  a payment.
* A net payment lists every leg amount it contains.
* Different currencies are never netted without an agreed conversion rule
  (the convention's ``cross_currency_rule``, or the swap's settlement
  currency).
* Netting across several swaps belongs to a portfolio or agreement layer;
  :func:`netting_entries` gives that layer the settlement obligations it needs.

Every payment, netted or gross, is created by the one swap payment engine,
:func:`commodex.instruments.cashflows.derivatives.swaps.generate_swap_cashflows`.
This module restates each leg amount into its settlement currency, decides
whether a group may net, and hands the amounts to the engine; the engine
groups them, holds back any group with an unresolved amount, and builds the
cash flows that :class:`Payment` records are read from (``Payment.cashflow``).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from ....core.conventions.settlement.netting import (
    NettingConvention,
    NettingEntry,
    check_netting_eligibility,
)
from ....core.conventions.settlement.types import CashObligation
from ...base.parties import PartyRole
from ...base.types import PartyReference
from ...cashflows.base import CashFlow
from ...cashflows.derivatives.swaps import (
    SwapCashFlowSpec,
    SwapCategory,
    SwapLegSpec,
    SwapPeriodSpec,
    generate_swap_cashflows,
)
from ..enums import AmountStatus, NetRounding, PaymentMethod
from ..exceptions import InvalidSwapTermsError
from ..legs.base import LegInputs, LegPeriodAmount, combine_status, evaluate_period
from ..pricing.common_pricing import pricing_inputs
from ..pricing.rounding import round_places
from ..types import currency_minor_digits
from .currency import to_settlement_currency

__all__ = [
    "NetLine",
    "NettingGroup",
    "NettingKey",
    "Payment",
    "amounts_by_line",
    "netting_entries",
    "netting_groups",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class NettingKey:
    """What a group of leg amounts shares."""

    payment_date: date
    currency: str
    parties: tuple[str, str]  # sorted party ids (or roles when no trade is given)
    agreement_id: str | None
    netting_set_id: str | None
    clearing_house: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class NetLine:
    """One leg amount inside a group, in the group's currency, signed from ``parties[0]``'s view (received > 0)."""

    leg_id: str
    period_id: str
    payer: str
    receiver: str
    status: AmountStatus
    amount: Decimal | None  # signed for parties[0]; None while unknown
    unrounded: Decimal | None
    original_currency: str
    fx_rate: Decimal | None = None
    fx_basis: str = "no conversion"


@dataclass(frozen=True, slots=True, kw_only=True)
class Payment:
    """One payment instruction: always positive, from ``payer`` to ``receiver``."""

    payer: str
    receiver: str
    amount: Decimal
    currency: str
    payment_date: date
    lines: tuple[tuple[str, str], ...]  # (leg_id, period_id) of every leg amount it settles
    cashflow: CashFlow | None = None  # the engine's cash flow this payment was read from


@dataclass(frozen=True, slots=True, kw_only=True)
class NettingGroup:
    """Leg amounts paying together, the payments they make, and why they were or were not netted."""

    key: NettingKey
    lines: tuple[NetLine, ...]
    status: AmountStatus
    netted: bool
    payments: tuple[Payment, ...]
    reasons: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()

    @property
    def payable(self) -> bool:
        """True only when every leg amount in the group is determined."""
        return self.status is AmountStatus.RESOLVED

    @property
    def known_gross(self) -> tuple[NetLine, ...]:
        """The leg amounts already known (provisional ones are estimates): information while the group is
    unresolved, never a payment."""
        return tuple(line for line in self.lines if line.amount is not None)

    @property
    def net(self) -> Decimal | None:
        """The net amount for ``parties[0]`` (received > 0), once payable and netted."""
        if not self.payable or not self.netted:
            return None
        if not self.payments:
            return Decimal(0)
        payment = self.payments[0]
        return payment.amount if payment.receiver == self.key.parties[0] else -payment.amount


def _party_ids(instrument, trade) -> dict[PartyRole, str]:
    if trade is None:
        return {role: role.value for role in instrument.roles}
    return {role: str(trade.parties[role].party_id) for role in instrument.roles}


def _agreement(instrument, trade) -> str | None:
    agreement = instrument.conventions.agreement or (trade.agreement if trade is not None else None)
    return None if agreement is None else agreement.agreement_id


def _places(instrument, currency: str, convention: NettingConvention | None) -> int:
    if convention is not None and convention.cash_decimal_places is not None:
        return convention.cash_decimal_places
    stated = {leg.rounding.places_for(currency) for leg in instrument.legs if str(leg.payment_currency) == currency}
    return stated.pop() if len(stated) == 1 else currency_minor_digits(currency)


def _obligations(instrument, key: NettingKey, lines, convention: NettingConvention, parties: tuple[str, str]):
    out = []
    for line in lines:
        if not line.amount:
            continue
        payer, receiver = (parties[1], parties[0]) if line.amount > 0 else (parties[0], parties[1])
        out.append(CashObligation(obligation_id=f"{instrument.instrument_id}:{line.leg_id}:{line.period_id}",
                                  contract_id=str(instrument.instrument_id), payer_id=payer, receiver_id=receiver,
                                  due_date=key.payment_date, convention_id=convention.convention_id,
                                  reference_version=convention.version, amount=abs(line.amount),
                                  currency=key.currency))
    return out


def _entries(instrument, key: NettingKey, obligations) -> tuple[NettingEntry, ...]:
    product = str(instrument.product_id) if instrument.product_id is not None else str(instrument.instrument_id)
    return tuple(NettingEntry(obligation=o, legal_agreement_id=key.agreement_id, netting_set_id=key.netting_set_id,
                              product_id=product, clearing_arrangement_id=key.clearing_house,
                              contractually_permitted=instrument.settlement_terms.payment_method is PaymentMethod.NET)
                 for o in obligations)


def _party_map(instrument, trade) -> tuple[dict[PartyRole, str], tuple[str, str], PartyRole]:
    ids = _party_ids(instrument, trade)
    parties = tuple(sorted(ids.values()))
    first = next(role for role, party in ids.items() if party == parties[0])
    return ids, parties, first


def netting_groups(instrument, inputs: LegInputs | None = None, *, trade=None,
                   convention: NettingConvention | None = None, amounts: Iterable[LegPeriodAmount] | None = None,
                   calendar=None, period_trades: Mapping[tuple[str, str], object] | None = None
                   ) -> tuple[NettingGroup, ...]:
    """Every payment group of ``instrument``, in payment-date order.

    ``amounts`` may be supplied (already evaluated leg amounts, for example
    from :func:`.determination.determine_periods`); otherwise every leg period
    is evaluated from ``inputs``. ``trade`` maps the roles to real parties.
    ``period_trades`` (keyed by leg and period id) gives a period other
    parties than ``trade``: after a novation, periods transferred to the
    incoming party pay between it and the remaining party, while earlier
    periods stay with the outgoing one. Each party pair nets on its own.
    """
    inputs = pricing_inputs(instrument, inputs or LegInputs())
    if amounts is None:
        evaluated = []
        for leg in instrument.legs:
            fx = (instrument.settlement_terms.fx_for(leg.price_rule.price_currency, leg.payment_currency)
                  if leg.converted else None)
            evaluated.extend(evaluate_period(leg, p, inputs, fx=fx) for p in instrument.periods(leg.leg_id,
                                                                                              calendar=calendar))
        amounts = evaluated
    amounts = tuple(amounts)
    period_trades = period_trades or {}
    maps: dict[int, tuple[dict[PartyRole, str], tuple[str, str], PartyRole]] = {}

    def party_map(amount):
        owner = period_trades.get((str(amount.leg_id), str(amount.period_id)), trade)
        if id(owner) not in maps:
            maps[id(owner)] = _party_map(instrument, owner)
        return maps[id(owner)]

    agreement = _agreement(instrument, trade)
    netting_set = None if instrument.conventions.netting_set is None else str(instrument.conventions.netting_set)
    clearing = (None if instrument.conventions.clearing_house is None
                else str(instrument.conventions.clearing_house.party_id))
    cross = convention.cross_currency_rule if convention is not None and convention.allow_cross_currency_netting \
        else None
    buckets: dict[NettingKey, list[NetLine]] = {}
    sources: dict[NettingKey, list[str]] = {}
    for amount in amounts:
        ids, parties, first = party_map(amount)
        restated = to_settlement_currency(instrument, amount, inputs)
        currency, rate, basis = restated.currency, restated.rate, restated.basis
        signed = None if restated.amount is None else (restated.amount if amount.receiver is first
                                                       else -restated.amount)
        unrounded = None if restated.unrounded is None else (restated.unrounded if amount.receiver is first
                                                             else -restated.unrounded)
        status = amount.status if not restated.missing or amount.status is not AmountStatus.RESOLVED \
            else AmountStatus.UNRESOLVED
        if cross is not None and currency != cross.settlement_currency:
            if not cross.supports_currency(currency):
                raise InvalidSwapTermsError(f"The netting convention has no rate for {currency}")
            factor = cross.fx_rates[currency]
            signed = None if signed is None else cross.convert(signed, currency)
            unrounded = None if unrounded is None else unrounded * factor
            rate = factor if rate is None else rate * factor
            basis = f"{basis}; netting convention rate {factor} ({cross.fx_reference_id or 'agreed rule'})"
            currency = cross.settlement_currency
        key = NettingKey(payment_date=amount.payment_date, currency=currency, parties=parties,
                         agreement_id=agreement, netting_set_id=netting_set, clearing_house=clearing)
        known = status in (AmountStatus.RESOLVED, AmountStatus.PROVISIONAL)
        buckets.setdefault(key, []).append(NetLine(
            leg_id=str(amount.leg_id), period_id=str(amount.period_id), payer=ids[amount.payer],
            receiver=ids[amount.receiver], status=status, amount=signed if known else None,
            unrounded=unrounded if known else None, original_currency=str(amount.currency), fx_rate=rate,
            fx_basis=basis))
        sources.setdefault(key, []).extend((*amount.missing, *restated.missing))
    method_net = instrument.settlement_terms.payment_method is PaymentMethod.NET
    rule = instrument.settlement_terms.net_rounding
    keys = sorted(buckets, key=lambda k: (k.payment_date, k.currency, k.parties))
    refs = {party: PartyReference(party_id=party) for key in keys for party in key.parties}
    rounded: dict[tuple, tuple] = {}
    unrounded: dict[tuple, tuple] = {}
    for pair in sorted({k.parties for k in keys}):  # the engine nets from one party's view: run it per pair
        pair_keys = [k for k in keys if k.parties == pair]
        once = _run_engine(instrument, pair_keys, buckets, refs, pair, unrounded=False)
        rounded.update({(pair, *k): v for k, v in once.items()})
        twice = (_run_engine(instrument, pair_keys, buckets, refs, pair, unrounded=True)
                 if rule is NetRounding.NET_ONLY else once)
        unrounded.update({(pair, *k): v for k, v in twice.items()})
    groups = []
    for key in keys:
        lines = tuple(buckets[key])
        status = combine_status(line.status for line in lines)
        missing = tuple(dict.fromkeys(sources[key]))
        reasons: list[str] = []
        netted = method_net and len(lines) > 1
        if not method_net:
            reasons.append("The swap pays gross")
        if netted and convention is not None and status is AmountStatus.RESOLVED:
            entries = _entries(instrument, key, _obligations(instrument, key, lines, convention, parties))
            if len(entries) > 1:
                decision = check_netting_eligibility(convention, entries)
                if not decision.eligible:
                    netted = False
                    reasons.extend(decision.reasons)
        payments: tuple[Payment, ...] = ()
        if status is AmountStatus.RESOLVED:
            if netted:
                payments = _net_payment(unrounded[_engine_key(key)], key, rule,
                                        _places(instrument, key.currency, convention))
            else:
                payments = _gross_payments(rounded[_engine_key(key)], key)
        groups.append(NettingGroup(key=key, lines=lines, status=status, netted=netted, payments=payments,
                                   reasons=tuple(reasons), missing=missing))
    return tuple(groups)


def _engine_key(key: NettingKey) -> tuple:
    return key.parties, key.payment_date, key.currency


def _engine_leg_id(line: NetLine) -> str:
    return f"{line.leg_id}@{line.period_id}"


def _run_engine(instrument, keys, buckets, refs, parties, *, unrounded: bool) -> dict[tuple, tuple]:
    """Hand every leg amount to the swap payment engine; return its netting groups by (date, currency).

    Each amount becomes one engine leg with one period, paid in the group's
    currency from the party that owes it. A known amount is supplied as the
    period's observation; an unknown or provisional one is left out, so the
    engine holds its whole group back.
    """
    legs = []
    for key in keys:
        for line in buckets[key]:
            value = line.unrounded if unrounded else line.amount
            known = line.status is AmountStatus.RESOLVED and value is not None
            if known and value != 0:
                payer, receiver = (parties[1], parties[0]) if value > 0 else (parties[0], parties[1])
            else:
                payer, receiver = line.payer, line.receiver
            period = SwapPeriodSpec(period_id=line.period_id, payment_date=key.payment_date,
                                    observations={"amount": abs(value)} if known else {})
            legs.append(SwapLegSpec(leg_id=_engine_leg_id(line), payer=refs[payer], receiver=refs[receiver],
                                    currency=key.currency, floating_reference_key="amount", quantity=Decimal(1),
                                    periods=(period,)))
    if not legs:
        return {}
    spec = SwapCashFlowSpec(cashflow_id_prefix=str(instrument.instrument_id), instrument_id=instrument.instrument_id,
                            category=SwapCategory.MULTI_LEG, legs=tuple(legs),
                            netting_agreement_id=keys[0].agreement_id or keys[0].netting_set_id
                            or keys[0].clearing_house)
    result = generate_swap_cashflows(spec, perspective_party=refs[parties[0]])
    nets = {str(cf.cashflow_id): cf for cf in result.net_cashflows}
    return {(g.payment_date, str(g.currency)): (g, nets.get(str(g.net_cashflow_id))
                                                 or (nets.get(str(g.leg_cashflows[0].cashflow_id))
                                                     if len(g.leg_cashflows) == 1 else None))
            for g in result.netting_groups}


def _line_of(cf: CashFlow) -> tuple[str, str]:
    leg, period = str(cf.leg_id).split("@", 1)
    return leg, period


def _net_payment(engine, key: NettingKey, rule: NetRounding, places: int) -> tuple[Payment, ...]:
    """The engine's net cash flow for a payable group, rounded once when the rule says so.

    Under ``NET_ONLY`` the engine nets the unrounded leg amounts and the net
    is rounded here, once; the payment's cash flow carries the rounded amount.
    """
    group, net_cf = engine
    if net_cf is None:
        raise InvalidSwapTermsError(f"The swap payment engine held back the payable group for {key.payment_date}")
    signed = net_cf.signed_amount or Decimal(0)  # signed for parties[0], the engine's perspective
    net = signed if rule is NetRounding.LEGS_THEN_NET else round_places(signed, places)
    if not net:
        return ()
    if net != signed:
        net_cf = replace(net_cf, amount=replace(net_cf.amount, value=abs(net)))
    receiver, payer = (key.parties[0], key.parties[1]) if net > 0 else (key.parties[1], key.parties[0])
    return (Payment(payer=payer, receiver=receiver, amount=abs(net), currency=key.currency,
                    payment_date=key.payment_date, lines=tuple(_line_of(cf) for cf in group.leg_cashflows),
                    cashflow=net_cf),)


def _gross_payments(engine, key: NettingKey) -> tuple[Payment, ...]:
    """One payment per non-zero leg amount, read from the engine's gross leg cash flows."""
    group, _ = engine
    return tuple(Payment(payer=cf.payer.party_id, receiver=cf.receiver.party_id, amount=cf.amount.value,
                         currency=key.currency, payment_date=key.payment_date, lines=(_line_of(cf),), cashflow=cf)
                 for cf in group.leg_cashflows if cf.amount.value)


def netting_entries(instrument, group: NettingGroup, convention: NettingConvention) -> tuple[NettingEntry, ...]:
    """The settlement obligations of a payable group, for netting across swaps in an agreement layer.

    Each leg amount becomes one gross cash obligation carrying the
    agreement, netting set, product and clearing arrangement, ready for
    :func:`~commodex.core.conventions.settlement.netting.net_obligations`.
    """
    if not group.payable:
        raise InvalidSwapTermsError("Only a payable group (every amount determined) gives settlement obligations")
    return _entries(instrument, group.key, _obligations(instrument, group.key, group.lines, convention,
                                                        group.key.parties))


def amounts_by_line(groups: Iterable[NettingGroup]) -> Mapping[tuple[str, str], NetLine]:
    """Every line of ``groups`` by (leg id, period id)."""
    return {(line.leg_id, line.period_id): line for group in groups for line in group.lines}
