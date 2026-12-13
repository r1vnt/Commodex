"""Check contractual declarations. Calendar validates calculated dependencies."""

from ....core.calendar.types import DateRange, TimeInterval
from .amendments import LifecycleRule
from .enums import LifecycleEvent
from .listing import ListingSpecification


def validate_lifecycle_specification(spec) -> None:
    if spec.listing is not None and not isinstance(spec.listing, ListingSpecification):
        raise TypeError("Expected ListingSpecification")
    period = spec.observation_period
    if period is not None:
        if not isinstance(period, (DateRange, TimeInterval)):
            raise TypeError("Expected a Calendar observation period")
        if period.start == period.end:
            raise ValueError("Empty observation period")
    if not spec.rules and spec.listing is None and period is None:
        raise ValueError("Lifecycle requires rules, listing terms or an observation period")
    dates = {}
    ids = set()
    for rule in spec.rules:
        if not isinstance(rule, LifecycleRule):
            raise TypeError("Expected LifecycleRule")
        key = rule.event, rule.occurrence_index
        if key in dates or rule.rule_id in ids:
            raise ValueError("Duplicate lifecycle event occurrence or rule ID")
        dates[key] = rule.fixed_date
        ids.add(rule.rule_id)
    pairs = {
        LifecycleEvent.FIRST_TRADE: LifecycleEvent.LAST_TRADE,
        LifecycleEvent.FIRST_NOTICE: LifecycleEvent.LAST_NOTICE,
        LifecycleEvent.FIRST_DELIVERY: LifecycleEvent.LAST_DELIVERY,
        LifecycleEvent.LISTING: LifecycleEvent.DELISTING,
    }
    for (event, index), start in dates.items():
        end = dates.get((pairs.get(event), index))
        if start and end and start > end:
            raise ValueError(f"{event.name} follows {pairs[event].name}")
