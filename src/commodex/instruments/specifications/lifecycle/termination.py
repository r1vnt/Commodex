"""termination event selectors."""

from .amendments import LifecycleRule
from .enums import LifecycleEvent


def termination(rule_id: str, **terms) -> LifecycleRule:
    return LifecycleRule(LifecycleEvent.TERMINATION, rule_id, **terms)


def delisting(rule_id: str, **terms) -> LifecycleRule:
    return LifecycleRule(LifecycleEvent.DELISTING, rule_id, **terms)
