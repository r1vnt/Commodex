"""Floating legs: a benchmark price, or a weighted combination, with a multiplier and differential.

P = multiplier x sum(weight_i x observed_i) + differential, where each
observed value is a single fixing (the last fixing day of the window) or an
average over the window. A single missing benchmark leaves the price
unresolved; a partial average makes it provisional.

When the swap's FX terms apply FX to each daily fixing, every fixing is
converted at that day's rate before averaging, and the period amount is not
converted again; a day with a fixing but no FX rate counts as not yet fixed.
"""

from __future__ import annotations

from dataclasses import replace

from ..enums import AmountStatus, FxApplication, LegKind
from ..pricing.conversion import daily_converted
from ..types import LegPriceRule
from .base import (
    LegInputs,
    LegPeriodAmount,
    apply_price_features,
    combine_status,
    finish,
    observe,
    period_quantity,
)

__all__ = ["evaluate_floating", "floating_rule"]


def floating_rule(*, currency: str, benchmarks, weights=(), averaging=None, unit: str | None = None,
                  multiplier=1, differential=0, lag_months: int = 0, window_months: int | None = None,
                  reference_type=None, fixing_day: str | None = None, hold_months: int | None = None,
                  hold_anchor_month: int = 1, conversion_factors=()) -> LegPriceRule:
    """A floating price rule over one or more benchmarks (``fixing_day``: "last" or "first" without averaging).

    For a 6-1-3 lagged average pass ``**LaggedAverage.parse("6-1-3").rule_terms()``.
    """
    return LegPriceRule(kind=LegKind.FLOATING, price_currency=currency, price_unit=unit,
                        benchmarks=tuple(benchmarks), weights=tuple(weights), averaging=averaging,
                        multiplier=multiplier, differential=differential, lag_months=lag_months,
                        window_months=window_months, reference_type=reference_type, fixing_day=fixing_day,
                        hold_months=hold_months, hold_anchor_month=hold_anchor_month,
                        conversion_factors=tuple(conversion_factors))


def _daily_fx(leg, inputs: LegInputs, fx) -> tuple[LegInputs, set[tuple[str, object]], list[str]]:
    """``inputs`` with each benchmark's fixings converted at that day's FX rate."""
    source = str(leg.price_rule.price_currency)
    pair = f"{fx.base}/{fx.quote}"
    rates = inputs.fx_rates.get(pair, {})
    converted, absent, fx_missing = dict(inputs.fixings), set(), []
    for benchmark in leg.price_rule.benchmarks:
        series, missing_days = daily_converted(inputs.series(benchmark.benchmark_id), rates,
                                               invert=source != str(fx.base))
        converted[benchmark.benchmark_id] = series
        absent |= {(benchmark.benchmark_id, d) for d in missing_days}
        fx_missing += [f"fx:{pair}@{d.isoformat()}" for d in missing_days]
    return replace(inputs, fixings=converted), absent, fx_missing


def evaluate_floating(leg, period, inputs: LegInputs, *, fx=None) -> LegPeriodAmount:
    rule = leg.price_rule
    daily = leg.converted and fx is not None and fx.application is FxApplication.DAILY_FIXING
    absent, fx_missing = set(), []
    observed_inputs = inputs
    if daily:
        observed_inputs, absent, fx_missing = _daily_fx(leg, inputs, fx)
    observations = [observe(b.benchmark_id, start, end, observed_inputs, averaging=rule.averaging,
                            single=rule.single_fixing_day, rounding=leg.rounding)
                    for b, start, end in rule.benchmark_windows(period.accrual_start, period.accrual_end)]
    status = combine_status(o.status for o in observations)
    missing = [k for o in observations for k in o.requirement_keys
               if not any(k == f"fixing:{b}@{d.isoformat()}" for b, d in absent)]
    missing += [k for k in dict.fromkeys(fx_missing)
                if any(k.endswith(d.isoformat()) for o in observations for d in o.missing)]
    price = None
    if status is not AmountStatus.UNRESOLVED:
        value = sum((w * o.value for w, o in zip(rule.weights, observations, strict=True)), start=0)
        price = leg.rounding.round_price(rule.multiplier * value + rule.differential)
        price, featured = apply_price_features(leg, price, inputs)
    else:
        featured = {}
    quantity, quantity_missing = period_quantity(leg, period, inputs)
    if quantity is None:
        status = AmountStatus.UNRESOLVED
    return finish(leg, period, price=price, quantity=quantity,
                  price_amount=price * quantity if price is not None and quantity is not None else None,
                  status=status, inputs=inputs, fx=fx, observations=observations,
                  missing=[*missing, *quantity_missing], fx_applied=daily,
                  components={"multiplier": rule.multiplier, "differential": rule.differential,
                              **{f"value:{o.benchmark_id}": o.value for o in observations}, **featured})
