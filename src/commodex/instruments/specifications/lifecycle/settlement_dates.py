"""settlement dates event selectors."""

from .amendments import LifecycleRule
from .enums import LifecycleEvent


def fixing(rule_id: str, **terms) -> LifecycleRule:
    return LifecycleRule(LifecycleEvent.FIXING, rule_id, **terms)


def publication(rule_id: str, **terms) -> LifecycleRule:
    return LifecycleRule(LifecycleEvent.PUBLICATION, rule_id, **terms)


def final_settlement(rule_id: str, **terms) -> LifecycleRule:
    return LifecycleRule(LifecycleEvent.FINAL_SETTLEMENT, rule_id, **terms)


def payment(rule_id: str, **terms) -> LifecycleRule:
    return LifecycleRule(LifecycleEvent.PAYMENT, rule_id, **terms)
