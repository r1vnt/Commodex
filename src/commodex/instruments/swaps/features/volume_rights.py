"""Volume rights: an accepted ``quantity`` election sets the volume of later periods.

The elected value is in the leg's own quantity terms: a quantity per period
for a constant or scheduled leg, a rate for a rate-based leg (the period
total then scales with the rate). It applies to the legs the feature names
(every non-monetary leg when it names none), from ``effective_from`` in the
election's details, or else from the first period starting after the
election was made, and up to ``until`` when stated. Earlier periods keep
their contracted volume. A production-linked or money-notional leg has no
volume a party can elect, so a right over one is refused.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ..enums import FeatureKind, QuantityKind
from ..exceptions import InvalidSwapFeatureError
from .elections import _day

__all__ = ["elected_quantities", "elected_value"]


def _date(value) -> date | None:
    value = _day(value)
    return value if value is None or type(value) is date else value.date()


def elected_value(election) -> Decimal:
    return Decimal(str(election.details["quantity"]))


def elected_quantities(instrument, feature, election, *, calendar=None) -> dict[tuple[str, str], Decimal]:
    """Each affected (leg id, period id) and the quantity the election gives it."""
    if feature.kind is not FeatureKind.VOLUME_RIGHTS:
        raise InvalidSwapFeatureError(f"{feature.feature_id} is a {feature.kind.value} feature, not a volume right")
    value = elected_value(election)
    start = _date(election.details.get("effective_from"))
    until = _date(election.details.get("until"))
    made = election.made_at.date()
    named = {str(i) for i in feature.leg_ids}
    legs = [leg for leg in instrument.legs if not named or str(leg.leg_id) in named]
    if unknown := named - {str(leg.leg_id) for leg in instrument.legs}:
        raise InvalidSwapFeatureError(f"{feature.feature_id} names legs the swap does not have: {sorted(unknown)}")
    out: dict[tuple[str, str], Decimal] = {}
    for leg in legs:
        rule = leg.quantity_rule
        if rule.monetary or rule.kind is QuantityKind.NOTIONAL:
            if named:
                raise InvalidSwapFeatureError(f"{feature.feature_id}: leg {leg.leg_id} has a money notional, not a "
                                              "volume")
            continue
        if rule.kind is QuantityKind.PRODUCTION_LINKED:
            raise InvalidSwapFeatureError(f"{feature.feature_id}: leg {leg.leg_id} takes its volume from reported "
                                          "production; no party can elect it")
        for period in instrument.periods(leg.leg_id, calendar=calendar):
            begins = period.accrual_start
            if (begins < start) if start is not None else (begins <= made):
                continue
            if until is not None and begins > until:
                continue
            if rule.kind is QuantityKind.RATE_BASED or period.quantity_rate is not None:
                if period.rate_count is None:
                    raise InvalidSwapFeatureError(f"{feature.feature_id}: leg {leg.leg_id} states no qualifying "
                                                  f"count for {period.period_id} to multiply the elected rate by")
                out[(str(leg.leg_id), str(period.period_id))] = value * period.rate_count
            else:
                out[(str(leg.leg_id), str(period.period_id))] = value
    return out
