"""delivery dates event selectors."""

from .amendments import LifecycleRule
from .enums import LifecycleEvent


def first_delivery(rule_id: str, **terms) -> LifecycleRule:
    return LifecycleRule(LifecycleEvent.FIRST_DELIVERY, rule_id, **terms)


def last_delivery(rule_id: str, **terms) -> LifecycleRule:
    return LifecycleRule(LifecycleEvent.LAST_DELIVERY, rule_id, **terms)
