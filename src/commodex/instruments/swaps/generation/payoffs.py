"""Payoff definitions from the shared Payoffs engine.

Two swap shapes map exactly onto shared payoff classes:

* **Fixed-floating** (one fixed and one floating leg on one benchmark):
  ``FixedFloatingSwapPayoff``, ``C_i = Q_i (S_i - K_i)`` from the floating
  receiver's side. A floating price ``m S + d`` becomes quantity ``m Q``
  and fixed price ``(K - d) / m``, used only when that division is exact.
* **Floating-floating** (two floating legs, one benchmark each, multiplier
  1): ``FloatingFloatingSwapPayoff``, ``C_i = Q_i (A_i - B_i - K_i)`` from
  the first leg's receiver, with ``K = d_B - d_A`` from the legs'
  differentials.

Both legs must share their periods, quantity, unit and payment currency, and
pay each other. Observation keys are ``"<period id>:average"`` (and
``"<period id>:average:b"`` for the second floating leg); ``observations``
gives their values from a resolution, so evaluating the payoff reproduces
the leg engine's net amounts (tests check this).

A swap with features (bounds, extension, cancellation, volume rights,
participation) never maps: the shared classes would drop the feature. Any
other shape has no shared payoff class that fits it exactly. Its
definition carries ``payoff=None`` and the reason: its amounts come from the
leg engine (``legs.base.evaluate_period``), never from an approximation.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import Any

from ...payoffs.linear.base import LinearDirection, LinearPeriodSpec
from ...payoffs.linear.fixed_floating import FixedFloatingSwapPayoff
from ...payoffs.linear.floating_floating import (
    FloatingFloatingSwapPayoff,
    FloatingLegBasis,
)
from ..enums import LegKind
from ..legs.fixed import base_fixed_price
from ..resolution.engine import SwapResolutionEngine, SwapResolutionInputs

__all__ = ["SwapPayoffDefinition", "average_key", "generate_payoffs", "observations", "second_average_key"]


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapPayoffDefinition:
    payoff_id: str
    leg_ids: tuple[str, ...]
    perspective: str | None  # the role the payoff is stated for
    payoff: Any  # a shared payoff object, or None when none fits exactly
    note: str = ""
    leg_for_key: tuple[tuple[str, str], ...] = ()  # (observation key suffix, leg id) pairs used by observations()


def average_key(period_id: str) -> str:
    return f"{period_id}:average"


def second_average_key(period_id: str) -> str:
    return f"{period_id}:average:b"


def _plain(leg) -> str | None:
    """Why a floating leg cannot map to a shared payoff, or None when it can."""
    rule = leg.price_rule
    if len(leg.benchmarks) != 1:
        return f"{leg.leg_id} prices on {len(leg.benchmarks)} benchmarks"
    if rule.conversion_factors:
        return f"{leg.leg_id} converts its price with physical factors"
    if rule.lag_months or rule.window_months:
        return f"{leg.leg_id} prices on a lagged average"
    if leg.quantity_rule.monetary:
        return f"{leg.leg_id} has a money notional"
    return None


def _paired(a, b) -> str | None:
    if a.payment_currency != b.payment_currency:
        return "the legs pay in different currencies"
    if a.quantity_rule.unit != b.quantity_rule.unit:
        return "the legs use different quantity units"
    if a.payer is not b.receiver or a.receiver is not b.payer:
        return "the legs do not pay each other"
    return None


def _aligned(state, a, b):
    """Pairs of (period of a, period of b) with equal dates and quantities, or a reason they do not align."""
    others = {(p.accrual_start, p.accrual_end): p for p in state.schedules.periods[str(b.leg_id)]}
    pairs = []
    for p in state.schedules.periods[str(a.leg_id)]:
        match = others.get((p.accrual_start, p.accrual_end))
        if match is None:
            return None, f"{a.leg_id} {p.period_id} has no matching {b.leg_id} period"
        qa, _ = state.quantities.quantities.get((str(a.leg_id), str(p.period_id)), (None, None))
        qb, _ = state.quantities.quantities.get((str(b.leg_id), str(match.period_id)), (None, None))
        if qa is None or qa != qb:
            return None, f"{p.period_id} quantities differ or are unknown"
        pairs.append((p, match, Decimal(qa)))
    return pairs, None


def _exact_divide(numerator: Decimal, denominator: Decimal) -> Decimal | None:
    with localcontext() as ctx:
        ctx.prec = 50
        quotient = numerator / denominator
        return quotient if quotient * denominator == numerator else None


def _fixed_floating(state, iid):
    legs = state.terms.instrument.legs
    fixed = next(leg for leg in legs if leg.kind is LegKind.FIXED)
    floating = next(leg for leg in legs if leg.kind is LegKind.FLOATING)
    reason = _plain(floating) or _paired(fixed, floating)
    if reason:
        return None, reason
    pairs, reason = _aligned(state, floating, fixed)
    if reason:
        return None, reason
    rule, fixed_rule = floating.price_rule, fixed.price_rule
    specs = []
    for p, match, quantity in pairs:
        k = fixed.rounding.round_price(fixed_rule.multiplier * base_fixed_price(fixed_rule, match.accrual_start)
                                       + fixed_rule.differential)
        price = _exact_divide(k - rule.differential, rule.multiplier)
        if price is None:
            return None, f"(K - d) / m is not exact for {p.period_id}"
        specs.append(LinearPeriodSpec(period_id=str(p.period_id), quantity=quantity * rule.multiplier,
                                      fixed_price=price, reference_key=average_key(str(p.period_id)),
                                      start_date=p.accrual_start, end_date=p.accrual_end))
    payoff = FixedFloatingSwapPayoff(payoff_id=f"{iid}:fixed_floating", currency=str(floating.payment_currency),
                                     periods=tuple(specs), floating_direction=LinearDirection.RECEIVE,
                                     fixed_direction=LinearDirection.PAY, quantity_unit=floating.quantity_rule.unit)
    return SwapPayoffDefinition(payoff_id=payoff.payoff_id, leg_ids=(str(fixed.leg_id), str(floating.leg_id)),
                                perspective=floating.receiver.value, payoff=payoff,
                                note="Shared fixed-floating payoff, stated for the floating receiver",
                                leg_for_key=(("average", str(floating.leg_id)),)), None


def _floating_floating(state, iid):
    first, second = state.terms.instrument.legs
    reason = _plain(first) or _plain(second) or _paired(first, second)
    if reason:
        return None, reason
    if first.price_rule.multiplier != 1 or second.price_rule.multiplier != 1:
        return None, "a floating multiplier other than 1 has no exact floating-floating form"
    pairs, reason = _aligned(state, first, second)
    if reason:
        return None, reason
    spread = second.price_rule.differential - first.price_rule.differential
    specs = tuple(LinearPeriodSpec(period_id=str(p.period_id), quantity=q, fixed_price=spread,
                                   reference_key=average_key(str(p.period_id)),
                                   secondary_reference_key=second_average_key(str(p.period_id)),
                                   start_date=p.accrual_start, end_date=p.accrual_end) for p, _, q in pairs)
    currency = str(first.payment_currency)
    payoff = FloatingFloatingSwapPayoff(payoff_id=f"{iid}:floating_floating", currency=currency, periods=specs,
                                        leg_a_basis=FloatingLegBasis(currency=currency,
                                                                     direction=LinearDirection.RECEIVE),
                                        leg_b_basis=FloatingLegBasis(currency=currency,
                                                                     direction=LinearDirection.PAY),
                                        quantity_unit=first.quantity_rule.unit)
    return SwapPayoffDefinition(payoff_id=payoff.payoff_id, leg_ids=(str(first.leg_id), str(second.leg_id)),
                                perspective=first.receiver.value, payoff=payoff,
                                note=f"Shared floating-floating payoff, stated for {first.leg_id}'s receiver",
                                leg_for_key=(("average", str(first.leg_id)), ("average:b", str(second.leg_id)))), None


def generate_payoffs(swap, context, inputs: SwapResolutionInputs | None = None) -> tuple[SwapPayoffDefinition, ...]:
    """The swap's payoff definitions for the version in force at the cutoff."""
    state = SwapResolutionEngine().run(swap, context, inputs, through="quantities")
    instrument = state.terms.instrument
    iid = str(instrument.instrument_id)
    kinds = sorted(leg.kind.value for leg in instrument.legs)
    definition, reason = None, f"legs {kinds} have no shared payoff class"
    if instrument.features:
        reason = "features " + ", ".join(f"{f.feature_id} ({f.kind.value})" for f in instrument.features) + \
                 " change the payoff"
    elif kinds == ["fixed", "floating"]:
        definition, reason = _fixed_floating(state, iid)
    elif kinds == ["floating", "floating"]:
        definition, reason = _floating_floating(state, iid)
    if definition is not None:
        return (definition,)
    return (SwapPayoffDefinition(payoff_id=f"{iid}:legs", leg_ids=tuple(str(leg.leg_id) for leg in instrument.legs),
                                 perspective=None, payoff=None,
                                 note=f"No shared payoff fits exactly ({reason}); each leg's amount comes from the "
                                      "leg engine (legs.base.evaluate_period)"),)


def observations(resolved, definition: SwapPayoffDefinition) -> dict[str, Decimal]:
    """The payoff's observation values from a resolution: each determined floating period's benchmark average.

    The average is the leg's observed benchmark value before its multiplier
    and differential, which the payoff applies itself.
    """
    if definition.payoff is None:
        return {}
    values: dict[str, Decimal] = {}
    for suffix, leg_id in definition.leg_for_key:
        for index, p in enumerate(resolved.leg_periods(leg_id)):
            if p.amount is None or not p.amount.observations or p.average is None:
                continue
            (observation,) = p.amount.observations
            anchor = definition.payoff.periods[index].period_id if index < len(definition.payoff.periods) else None
            if anchor is not None and observation.value is not None:
                values[f"{anchor}:{suffix}"] = observation.value
    return values
