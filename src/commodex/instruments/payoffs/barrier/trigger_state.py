"""Barrier trigger state, confirmed external barrier events, and carried state helpers (Section 11.3)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..enums import BoundaryTreatment
from ..primitives.types import _exact_decimal

__all__ = (
    "BarrierTriggerStatus",
    "BarrierAction",
    "BarrierDirection",
    "ExternalBarrierEvent",
    "BarrierTriggerState",
    "is_barrier_crossed",
    "resolve_prior_or_external_trigger",
)


class BarrierTriggerStatus(StrEnum):
    """Three-valued deterministic barrier monitoring status."""

    TRIGGERED = "triggered"
    NOT_TRIGGERED = "not_triggered"
    INDETERMINATE = "indeterminate"


class BarrierAction(StrEnum):
    """Contractual consequence when a barrier is triggered."""

    KNOCK_IN = "knock_in"
    KNOCK_OUT = "knock_out"


class BarrierDirection(StrEnum):
    """Direction of barrier crossing."""

    UP = "up"
    DOWN = "down"


@dataclass(frozen=True, slots=True, kw_only=True)
class ExternalBarrierEvent:
    """Externally confirmed barrier event (e.g. exchange/calculation-agent breach notice) (Section 11.3)."""

    event_id: str
    barrier_id: str
    triggered: bool
    trigger_time: datetime | None = None
    trigger_price: Decimal | None = None
    source_reference: str | None = None
    is_confirmed: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_id", _text(self.event_id, "event_id"))
        object.__setattr__(self, "barrier_id", _text(self.barrier_id, "barrier_id"))
        if not isinstance(self.triggered, bool):
            raise TypeError("ExternalBarrierEvent.triggered must be a bool")
        if self.trigger_time is not None and (
            not isinstance(self.trigger_time, datetime) or self.trigger_time.tzinfo is None
        ):
            raise ValueError("trigger_time must be a timezone-aware datetime or None")
        if self.trigger_price is not None:
            object.__setattr__(self, "trigger_price", _exact_decimal(self.trigger_price, "trigger_price"))
        if not isinstance(self.is_confirmed, bool):
            raise TypeError("ExternalBarrierEvent.is_confirmed must be a bool")


@dataclass(frozen=True, slots=True, kw_only=True)
class BarrierTriggerState:
    """Resolved barrier trigger assessment including timing, price, soft fraction, and Parisian duration."""

    status: BarrierTriggerStatus
    triggered_at: datetime | None = None
    trigger_price: Decimal | None = None
    breach_fraction: Decimal = Decimal("0")  # in [0, 1]; used by soft barriers (1 = full trigger)
    consecutive_breach_hours: Decimal = Decimal("0")
    cumulative_breach_hours: Decimal = Decimal("0")
    source: str = "monitoring"
    detail: str = ""

    @property
    def is_triggered(self) -> bool:
        return self.status is BarrierTriggerStatus.TRIGGERED

    @property
    def is_indeterminate(self) -> bool:
        return self.status is BarrierTriggerStatus.INDETERMINATE


def is_barrier_crossed(
    price: Decimal,
    barrier_level: Decimal,
    direction: BarrierDirection,
    boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE,
) -> bool:
    """Evaluate inclusive or exclusive barrier crossing for a single observed price."""
    strict = boundary is BoundaryTreatment.STRICT
    if direction is BarrierDirection.UP:
        return price > barrier_level if strict else price >= barrier_level
    return price < barrier_level if strict else price <= barrier_level


def resolve_prior_or_external_trigger(
    context: Any,
    *,
    external_event_key: str | None = None,
) -> BarrierTriggerState | None:
    """Check carried ``PayoffState.barrier_triggered`` and confirmed ``ExternalBarrierEvent`` before path scanning."""
    if context is None:
        return None

    # 1. Previously triggered carried barrier state (Section 11.3)
    st = getattr(context, "contractual_state", None)
    if st is not None and getattr(st, "barrier_triggered", None) is True:
        return BarrierTriggerState(
            status=BarrierTriggerStatus.TRIGGERED,
            triggered_at=getattr(st, "as_of", None),
            breach_fraction=Decimal("1"),
            source="prior_state",
            detail="previously_triggered_barrier_state",
        )

    # 2. Confirmed external barrier event (Section 11.3)
    ext: Any = None
    if isinstance(context, Mapping):
        if external_event_key and external_event_key in context:
            ext = context[external_event_key]
        elif "external_barrier_event" in context:
            ext = context["external_barrier_event"]
    elif external_event_key and hasattr(context, "get_observation_value"):
        v, ok, _ = context.get_observation_value(external_event_key)
        if ok:
            ext = v

    if isinstance(ext, ExternalBarrierEvent) and ext.is_confirmed:
        return BarrierTriggerState(
            status=BarrierTriggerStatus.TRIGGERED if ext.triggered else BarrierTriggerStatus.NOT_TRIGGERED,
            triggered_at=ext.trigger_time,
            trigger_price=ext.trigger_price,
            breach_fraction=Decimal("1") if ext.triggered else Decimal("0"),
            source="external_event",
            detail=f"confirmed_external_event:{ext.event_id}",
        )

    return None
