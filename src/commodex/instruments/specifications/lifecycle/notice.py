"""notice event selectors."""

from .amendments import LifecycleRule
from .enums import LifecycleEvent


def first_notice(rule_id: str, **terms) -> LifecycleRule:
    return LifecycleRule(LifecycleEvent.FIRST_NOTICE, rule_id, **terms)


def last_notice(rule_id: str, **terms) -> LifecycleRule:
    return LifecycleRule(LifecycleEvent.LAST_NOTICE, rule_id, **terms)
