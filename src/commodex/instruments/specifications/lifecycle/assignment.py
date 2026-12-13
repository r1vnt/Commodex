"""assignment event selectors."""

from .amendments import LifecycleRule
from .enums import LifecycleEvent


def assignment(rule_id: str, **terms) -> LifecycleRule:
    return LifecycleRule(LifecycleEvent.ASSIGNMENT, rule_id, **terms)
