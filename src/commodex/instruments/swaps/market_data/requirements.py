"""Market data a later pricing engine needs, and whether the plain swap formula suits the swap.

A pricing engine can value a plain fixed-floating swap as

    V_t = sum_i Q_i D(t, T_i) (E_t[S_i] - K_i)

with zero-value fixed price ``K* = sum Q_i D_i E_i / sum Q_i D_i``: a
volume- and discount-weighted average of expected period prices, not a
simple one when volumes vary. Commodex evaluates neither expression. It
lists what the engine needs (forward prices for each unfixed day, keyed by
the pinned futures contract where there is one; a discount factor to each
payment date; FX where payments are converted) and flags every feature that
makes the formula unsuitable.

Curves are declared with ``base.curves.CurveDeclaration``, which states
whether they hold forward or futures prices.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ...base.curves import CurveDeclaration, CurveKind, CurveRole
from ..enums import FxApplication, FxConversionKind, LegKind, QuantityKind
from ..resolution.engine import SwapResolutionEngine, SwapResolutionInputs

__all__ = [
    "CurveDeclaration",
    "CurveKind",
    "CurveRole",
    "FormulaSuitability",
    "SwapMarketDataNeed",
    "formula_suitability",
    "market_data_requirements",
    "remaining_fixings",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class SwapMarketDataNeed:
    role: str  # "forward_price", "discount" or "fx"
    subject_id: str  # a benchmark, a pinned contract, a currency or a currency pair
    leg_id: str | None
    period_id: str | None
    dates: tuple[date, ...]  # the fixing days or the payment date the value is needed for
    description: str
    curve_kind: CurveKind | None = None  # the curve kind the subject calls for, when it calls for one


@dataclass(frozen=True, slots=True, kw_only=True)
class FormulaSuitability:
    """Whether ``V = sum Q D (E[S] - K)`` values the swap, with the reasons it does not and cautions where it might."""

    suitable: bool
    reasons: tuple[str, ...]  # each makes the plain formula wrong for this swap
    cautions: tuple[str, ...] = ()  # the formula applies, but its inputs need care


def formula_suitability(swap) -> FormulaSuitability:
    """Read the swap's terms and say whether the plain fixed-floating formula values it."""
    instrument = getattr(swap, "swap", None) or getattr(swap, "instrument", None) or swap
    reasons, cautions = [], []
    kinds = sorted(leg.kind.value for leg in instrument.legs)
    if kinds != ["fixed", "floating"]:
        reasons.append(f"legs are {kinds}, not one fixed and one floating leg")
    for feature in instrument.features:
        reasons.append(f"feature {feature.feature_id} ({feature.kind.value}) is optional or non-linear")
    for leg in instrument.legs:
        rule, quantity = leg.price_rule, leg.quantity_rule
        if leg.kind in (LegKind.FORMULA, LegKind.TOTAL_RETURN, LegKind.FINANCING):
            reasons.append(f"{leg.leg_id} is a {leg.kind.value} leg")
        if quantity.kind is QuantityKind.PRODUCTION_LINKED:
            reasons.append(f"{leg.leg_id}'s quantity depends on production, which may move with the price")
        if getattr(rule, "compounding", False):
            reasons.append(f"{leg.leg_id} compounds a rate")
        if rule.lag_months or rule.window_months:
            cautions.append(f"{leg.leg_id} prices on a lagged average: its expected price uses earlier forwards")
        if leg.kind is LegKind.FLOATING and len(leg.benchmarks) > 1:
            cautions.append(f"{leg.leg_id} averages {len(leg.benchmarks)} benchmarks: expect each separately")
        if leg.rounding is not None and getattr(leg.rounding, "fixing_places", None) is not None:
            cautions.append(f"{leg.leg_id} rounds each fixing, which is slightly non-linear")
    for fx in instrument.settlement_terms.fx:
        if fx.kind is FxConversionKind.QUANTO_FIXED:
            reasons.append(f"a quanto conversion into {fx.base}/{fx.quote} needs a quanto adjustment")
        elif fx.application is FxApplication.DAILY_FIXING:
            reasons.append("each fixing converts at that day's FX rate, so price and FX co-move inside the average")
        else:
            cautions.append(f"payments convert at an FX fixing ({fx.base}/{fx.quote}): value each in its currency")
    sector = type(swap).__name__ if swap is not instrument else ""
    if sector in ("StrikePriceContract", "VirtualPPA") or getattr(swap, "settlement_floor", None) is not None:
        reasons.append(f"{sector or 'the swap'} has a negative-price rule or settlement floor, which is optional")
    if getattr(swap, "negative_rule", None) is not None and str(getattr(swap.negative_rule, "value", "")) \
            != "pay_as_usual":
        reasons.append("a negative-price rule changes the payoff when prices are below zero")
    return FormulaSuitability(suitable=not reasons, reasons=tuple(dict.fromkeys(reasons)),
                              cautions=tuple(dict.fromkeys(cautions)))


def remaining_fixings(state, period) -> dict[str, tuple[tuple[date, str], ...]]:
    """For each benchmark of ``period``, its fixing days after the evaluated day still without a value.

    Each day is paired with the subject a forward price is needed for: the
    pinned futures contract when the period is priced off futures, otherwise
    the benchmark itself.
    """
    market = state.pricing.inputs
    day = state.as_of.date()
    pinned = state.schedules.pinned.get((period.leg_id, period.period_id))
    by_day = {d: str(pinned.pin_on(d).instrument_id) for d in pinned.days} if pinned is not None else {}
    out = {}
    for window in state.schedules.windows.get((period.leg_id, period.period_id), ()):
        days, _ = market.fixing_days(window.benchmark_id, window.start, window.end)
        known = market.fixings.get(window.benchmark_id, {})
        open_days = [d for d in days if d not in known or d > day]
        out[window.benchmark_id] = tuple((d, str(by_day.get(d, window.benchmark_id))) for d in open_days)
    return out


def market_data_requirements(swap, context, inputs: SwapResolutionInputs | None = None, *,
                             valuation_currency: str | None = None) -> tuple[SwapMarketDataNeed, ...]:
    """Forward prices, discount factors and FX a pricing engine needs at the cutoff, never fetched here."""
    engine = SwapResolutionEngine()
    state = engine.run(swap, context, inputs)
    resolved = engine.finish(state)
    instrument = state.terms.instrument
    day = context.effective_at.date()
    needs: list[SwapMarketDataNeed] = []
    for p in resolved.periods:
        leg = instrument.leg(p.leg_id)
        if not p.resolved:
            for benchmark_id, open_days in remaining_fixings(state, p).items():
                subjects: dict[str, list[date]] = {}
                for d, subject in open_days:
                    subjects.setdefault(subject, []).append(d)
                for subject, days in subjects.items():
                    futures = subject != benchmark_id
                    needs.append(SwapMarketDataNeed(
                        role="forward_price", subject_id=subject, leg_id=p.leg_id, period_id=p.period_id,
                        dates=tuple(days), curve_kind=CurveKind.FUTURES_PRICES if futures else None,
                        description=f"expected {benchmark_id} fixings" + (f" on pinned contract {subject}"
                                                                          if futures else "")))
        if p.payment_date > day and (p.gross_amount is None or p.paid < p.gross_amount):
            needs.append(SwapMarketDataNeed(role=CurveRole.DISCOUNT.value, subject_id=str(leg.payment_currency),
                                            leg_id=p.leg_id, period_id=p.period_id, dates=(p.payment_date,),
                                            description=f"discount factor to {p.payment_date}"))
            if valuation_currency and str(leg.payment_currency) != valuation_currency.upper():
                needs.append(SwapMarketDataNeed(role=CurveRole.FX.value,
                                                subject_id=f"{leg.payment_currency}/{valuation_currency.upper()}",
                                                leg_id=p.leg_id, period_id=p.period_id, dates=(p.payment_date,),
                                                description=f"forward FX to {p.payment_date}"))
    return tuple(needs)
