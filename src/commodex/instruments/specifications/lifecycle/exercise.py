"""exercise event selectors."""

from .amendments import LifecycleRule
from .enums import LifecycleEvent


def exercise(rule_id: str, **terms) -> LifecycleRule:
    return LifecycleRule(LifecycleEvent.EXERCISE, rule_id, **terms)


def exercise_cutoff(rule_id: str, **terms) -> LifecycleRule:
    return LifecycleRule(LifecycleEvent.EXERCISE_CUTOFF, rule_id, **terms)
