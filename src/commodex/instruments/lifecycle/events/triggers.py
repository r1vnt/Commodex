"""Evaluation of contractual lifecycle event triggers across all 10 trigger types."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ..enums import LifecycleTriggerType
from ..types import LifecycleEvent, LifecycleEventId, LifecycleTrigger, TemporalPoint, _temporal_point
from .base import has_event_occurred

__all__ = (
    "TriggerEvaluationResult",
    "evaluate_trigger",
)


@dataclass(frozen=True, slots=True)
class TriggerEvaluationResult:
    """Structured outcome of evaluating a :class:`LifecycleTrigger`."""

    trigger_id: str
    trigger_type: LifecycleTriggerType
    fired: bool
    reason: str = ""
    matched_event_ids: tuple[LifecycleEventId, ...] = ()


def _compare_time(now: TemporalPoint, target: TemporalPoint) -> int:
    if type(now) is date and type(target) is date:
        return -1 if now < target else (1 if now > target else 0)
    if isinstance(now, UTCTimestamp) and isinstance(target, UTCTimestamp):
        return -1 if now < target else (1 if now > target else 0)
    now_day = now if type(now) is date else now.value.date()
    tgt_day = target if type(target) is date else target.value.date()
    return -1 if now_day < tgt_day else (1 if now_day > tgt_day else 0)


def evaluate_trigger(
    trigger: LifecycleTrigger,
    *,
    current_time: date | datetime | UTCTimestamp | None = None,
    events: Iterable[LifecycleEvent] = (),
    conditions_satisfied: bool | None = None,
    external_confirmed: bool = False,
    manual_confirmed: bool = False,
    threshold_breached: bool | None = None,
    observation_available: bool = False,
    sub_results: Iterable[TriggerEvaluationResult] = (),
) -> TriggerEvaluationResult:
    """Evaluate whether ``trigger`` has fired without conflating schedule dates with real-world confirmation."""
    if not isinstance(trigger, LifecycleTrigger):
        raise TypeError("trigger must be a LifecycleTrigger")
    kind = LifecycleTriggerType(trigger.trigger_kind)
    now = _temporal_point(current_time, "current_time") if current_time is not None else None
    event_list = tuple(events)

    if kind in (LifecycleTriggerType.DATE_BASED, LifecycleTriggerType.TIME_BASED, LifecycleTriggerType.RECURRING):
        if trigger.triggered_at is None or now is None:
            return TriggerEvaluationResult(trigger.trigger_id, kind, False, "Missing scheduled or current time")
        if kind is LifecycleTriggerType.TIME_BASED and (type(trigger.triggered_at) is date or type(now) is date):
            return TriggerEvaluationResult(
                trigger.trigger_id,
                kind,
                False,
                "TIME_BASED trigger requires exact timezone-aware timestamps",
            )
        fired = _compare_time(now, trigger.triggered_at) >= 0
        return TriggerEvaluationResult(
            trigger.trigger_id,
            kind,
            fired,
            "Scheduled time reached" if fired else "Scheduled time not yet reached",
        )

    if kind is LifecycleTriggerType.RELATIVE:
        anchor_id = trigger.parameters.get("anchor_event_id")
        if not anchor_id:
            return TriggerEvaluationResult(trigger.trigger_id, kind, False, "Missing anchor_event_id parameter")
        target = LifecycleEventId(str(anchor_id))
        matched = [e for e in event_list if e.event_id == target and has_event_occurred(e)]
        fired = bool(matched)
        return TriggerEvaluationResult(
            trigger.trigger_id,
            kind,
            fired,
            "Anchor event occurred" if fired else f"Waiting for anchor event {target!r} to occur",
            matched_event_ids=tuple(e.event_id for e in matched),
        )

    if kind is LifecycleTriggerType.CONDITIONAL:
        fired = conditions_satisfied is True
        return TriggerEvaluationResult(
            trigger.trigger_id,
            kind,
            fired,
            "All required conditions satisfied" if fired else "Required conditions not yet satisfied",
        )

    if kind is LifecycleTriggerType.EXTERNAL:
        fired = bool(external_confirmed)
        return TriggerEvaluationResult(
            trigger.trigger_id,
            kind,
            fired,
            "External confirmation received" if fired else "Awaiting external confirmation",
        )

    if kind is LifecycleTriggerType.MANUAL:
        fired = bool(manual_confirmed)
        return TriggerEvaluationResult(
            trigger.trigger_id,
            kind,
            fired,
            "Manual occurrence supplied" if fired else "Awaiting manual trigger",
        )

    if kind is LifecycleTriggerType.THRESHOLD:
        fired = threshold_breached is True
        return TriggerEvaluationResult(
            trigger.trigger_id,
            kind,
            fired,
            "External threshold condition met" if fired else "Threshold condition not met",
        )

    if kind is LifecycleTriggerType.OBSERVATION_BASED:
        fired = bool(observation_available)
        return TriggerEvaluationResult(
            trigger.trigger_id,
            kind,
            fired,
            "Required benchmark/measurement observation available"
            if fired
            else "Required observation unavailable",
        )

    # COMPOSITE
    subs = tuple(sub_results)
    if not subs:
        return TriggerEvaluationResult(trigger.trigger_id, kind, False, "No sub-trigger evaluations supplied")
    mode = str(trigger.parameters.get("mode", "all")).lower()
    if mode == "any":
        fired = any(r.fired for r in subs)
    else:
        fired = all(r.fired for r in subs)
    matched_ids = tuple(eid for r in subs for eid in r.matched_event_ids)
    return TriggerEvaluationResult(
        trigger.trigger_id,
        kind,
        fired,
        f"Composite trigger ({mode}) {'fired' if fired else 'not fired'}",
        matched_event_ids=matched_ids,
    )
