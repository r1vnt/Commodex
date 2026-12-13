"""expiry event selectors."""

from .amendments import LifecycleRule
from .enums import LifecycleEvent


def expiry(rule_id: str, **terms) -> LifecycleRule:
    return LifecycleRule(LifecycleEvent.EXPIRY, rule_id, **terms)
