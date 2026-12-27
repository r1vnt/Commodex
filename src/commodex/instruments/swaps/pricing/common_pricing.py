"""Common pricing: which days a swap with several averaged references prices on.

A basis or crack swap may average two benchmarks with different holidays.

======================================  =====================================================
Common pricing applies                  only days on which every benchmark is published
Common pricing does not apply           each benchmark over its own publication days
======================================  =====================================================

The two rules give different averages from the same prices, so the choice
is a required term (``SwapConventions.common_pricing``) on any swap that
averages more than one benchmark.

A leg never sees the other legs, so the swap passes the common group to
each leg through its inputs: :func:`pricing_inputs` fills
``LegInputs.common_pricing`` from the swap's terms.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

from ....core.calendar import business_days as bd
from ..enums import CommonPricing
from ..exceptions import InvalidSwapTermsError

__all__ = ["averaged_benchmarks", "pricing_days", "pricing_inputs", "requires_common_pricing"]


def _days(start: date, end: date) -> tuple[date, ...]:
    return tuple(start + timedelta(days=i) for i in range(max((end - start).days + 1, 0)))


def pricing_days(start: date, end: date, calendars: Mapping[str, Any], rule: CommonPricing | str,
                 ) -> dict[str, tuple[date, ...]]:
    """Each benchmark's pricing days in ``[start, end]`` under ``rule``.

    ``calendars`` maps each benchmark to its publication calendar (None for
    weekdays). Under common pricing every benchmark gets the same days: those
    that are publication days of all of them.
    """
    rule = CommonPricing(rule)
    own = {b: tuple(d for d in _days(start, end) if bd.is_business_day(d, c)) for b, c in calendars.items()}
    if rule is CommonPricing.DOES_NOT_APPLY or not own:
        return own
    shared = set.intersection(*(set(days) for days in own.values()))
    common = tuple(sorted(shared))
    return {b: common for b in own}


def averaged_benchmarks(instrument) -> tuple[str, ...]:
    """The distinct benchmarks a swap averages, across all its legs."""
    found: dict[str, None] = {}
    for leg in instrument.legs:
        rule = leg.price_rule
        if rule.formula is not None:
            for c in rule.formula.components:
                if c.averaging is not None:
                    found[c.benchmark.benchmark_id] = None
        elif rule.averaging is not None:
            for b in rule.benchmarks:
                found[b.benchmark_id] = None
    return tuple(found)


def requires_common_pricing(instrument) -> bool:
    """True when the swap averages more than one benchmark, so the common pricing term must be stated."""
    return len(averaged_benchmarks(instrument)) > 1


def pricing_inputs(instrument, inputs):
    """``inputs`` with the swap's common pricing group set, if common pricing applies."""
    rule = instrument.conventions.common_pricing
    averaged = averaged_benchmarks(instrument)
    if len(averaged) > 1 and rule is None:
        raise InvalidSwapTermsError(
            f"Swap {instrument.instrument_id} averages {', '.join(averaged)}; state whether common pricing applies")
    group = averaged if rule is CommonPricing.APPLIES and len(averaged) > 1 else ()
    if tuple(inputs.common_pricing) == group:
        return inputs
    return replace(inputs, common_pricing=group)
