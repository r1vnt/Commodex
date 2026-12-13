"""Lifecycle event status transitions and occurrence-confirmation guards.

Critically enforces that reaching a scheduled date or status (``PROJECTED``,
``SCHEDULED``, ``CONFIRMED``, ``DUE``) is NEVER equivalent to confirming that
the real-world event has occurred.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import Mapping

from ..enums import LifecycleEventStatus

__all__ = (
    "ALLOWED_STATUS_TRANSITIONS",
    "OCCURRED_STATUSES",
    "SCHEDULED_ONLY_STATUSES",
    "TERMINAL_STATUSES",
    "can_transition_status",
    "validate_status_transition",
    "is_occurrence_confirmed",
    "is_terminal_status",
    "is_scheduled_only_status",
)

SCHEDULED_ONLY_STATUSES: frozenset[LifecycleEventStatus] = frozenset(
    {
        LifecycleEventStatus.PROJECTED,
        LifecycleEventStatus.SCHEDULED,
        LifecycleEventStatus.CONFIRMED,
        LifecycleEventStatus.PENDING,
        LifecycleEventStatus.DUE,
        LifecycleEventStatus.DEFERRED,
    }
)

OCCURRED_STATUSES: frozenset[LifecycleEventStatus] = frozenset(
    {
        LifecycleEventStatus.OCCURRED,
        LifecycleEventStatus.COMPLETED,
    }
)

TERMINAL_STATUSES: frozenset[LifecycleEventStatus] = frozenset(
    {
        LifecycleEventStatus.COMPLETED,
        LifecycleEventStatus.FAILED,
        LifecycleEventStatus.CANCELLED,
        LifecycleEventStatus.SUPERSEDED,
        LifecycleEventStatus.NOT_APPLICABLE,
    }
)

ALLOWED_STATUS_TRANSITIONS: Mapping[LifecycleEventStatus, frozenset[LifecycleEventStatus]] = MappingProxyType(
    {
        LifecycleEventStatus.PROJECTED: frozenset(
            {
                LifecycleEventStatus.SCHEDULED,
                LifecycleEventStatus.CONFIRMED,
                LifecycleEventStatus.CANCELLED,
                LifecycleEventStatus.SUPERSEDED,
                LifecycleEventStatus.NOT_APPLICABLE,
            }
        ),
        LifecycleEventStatus.SCHEDULED: frozenset(
            {
                LifecycleEventStatus.CONFIRMED,
                LifecycleEventStatus.PENDING,
                LifecycleEventStatus.DUE,
                LifecycleEventStatus.DEFERRED,
                LifecycleEventStatus.CANCELLED,
                LifecycleEventStatus.SUPERSEDED,
                LifecycleEventStatus.NOT_APPLICABLE,
            }
        ),
        LifecycleEventStatus.CONFIRMED: frozenset(
            {
                LifecycleEventStatus.PENDING,
                LifecycleEventStatus.DUE,
                LifecycleEventStatus.OCCURRED,
                LifecycleEventStatus.DEFERRED,
                LifecycleEventStatus.CANCELLED,
                LifecycleEventStatus.SUPERSEDED,
            }
        ),
        LifecycleEventStatus.PENDING: frozenset(
            {
                LifecycleEventStatus.DUE,
                LifecycleEventStatus.OCCURRED,
                LifecycleEventStatus.PARTIALLY_COMPLETED,
                LifecycleEventStatus.COMPLETED,
                LifecycleEventStatus.FAILED,
                LifecycleEventStatus.DEFERRED,
                LifecycleEventStatus.CANCELLED,
                LifecycleEventStatus.SUPERSEDED,
                LifecycleEventStatus.DISPUTED,
            }
        ),
        LifecycleEventStatus.DUE: frozenset(
            {
                LifecycleEventStatus.OCCURRED,
                LifecycleEventStatus.PARTIALLY_COMPLETED,
                LifecycleEventStatus.COMPLETED,
                LifecycleEventStatus.FAILED,
                LifecycleEventStatus.DEFERRED,
                LifecycleEventStatus.CANCELLED,
                LifecycleEventStatus.SUPERSEDED,
                LifecycleEventStatus.DISPUTED,
            }
        ),
        LifecycleEventStatus.OCCURRED: frozenset(
            {
                LifecycleEventStatus.PARTIALLY_COMPLETED,
                LifecycleEventStatus.COMPLETED,
                LifecycleEventStatus.FAILED,
                LifecycleEventStatus.DISPUTED,
                LifecycleEventStatus.SUPERSEDED,
            }
        ),
        LifecycleEventStatus.PARTIALLY_COMPLETED: frozenset(
            {
                LifecycleEventStatus.COMPLETED,
                LifecycleEventStatus.FAILED,
                LifecycleEventStatus.DISPUTED,
                LifecycleEventStatus.CANCELLED,
                LifecycleEventStatus.SUPERSEDED,
            }
        ),
        LifecycleEventStatus.DEFERRED: frozenset(
            {
                LifecycleEventStatus.SCHEDULED,
                LifecycleEventStatus.CONFIRMED,
                LifecycleEventStatus.PENDING,
                LifecycleEventStatus.DUE,
                LifecycleEventStatus.CANCELLED,
                LifecycleEventStatus.SUPERSEDED,
            }
        ),
        LifecycleEventStatus.DISPUTED: frozenset(
            {
                LifecycleEventStatus.COMPLETED,
                LifecycleEventStatus.FAILED,
                LifecycleEventStatus.CANCELLED,
                LifecycleEventStatus.SUPERSEDED,
                LifecycleEventStatus.PENDING,
            }
        ),
        LifecycleEventStatus.COMPLETED: frozenset({LifecycleEventStatus.SUPERSEDED, LifecycleEventStatus.DISPUTED}),
        LifecycleEventStatus.FAILED: frozenset({LifecycleEventStatus.SUPERSEDED, LifecycleEventStatus.DISPUTED}),
        LifecycleEventStatus.CANCELLED: frozenset({LifecycleEventStatus.SUPERSEDED}),
        LifecycleEventStatus.SUPERSEDED: frozenset(),
        LifecycleEventStatus.NOT_APPLICABLE: frozenset({LifecycleEventStatus.SUPERSEDED}),
    }
)


def can_transition_status(
    current: LifecycleEventStatus | str,
    target: LifecycleEventStatus | str,
) -> bool:
    """Return True if transitioning from ``current`` to ``target`` is permitted."""
    cur = LifecycleEventStatus(current)
    tgt = LifecycleEventStatus(target)
    if cur is tgt:
        return True
    return tgt in ALLOWED_STATUS_TRANSITIONS[cur]


def validate_status_transition(
    current: LifecycleEventStatus | str,
    target: LifecycleEventStatus | str,
) -> None:
    """Raise ValueError if transitioning from ``current`` to ``target`` is invalid."""
    cur = LifecycleEventStatus(current)
    tgt = LifecycleEventStatus(target)
    if not can_transition_status(cur, tgt):
        raise ValueError(f"Invalid lifecycle event status transition: {cur.value!r} -> {tgt.value!r}")


def is_occurrence_confirmed(status: LifecycleEventStatus | str) -> bool:
    """Return True ONLY when an event has genuinely occurred or completed (never for SCHEDULED/DUE)."""
    return LifecycleEventStatus(status) in OCCURRED_STATUSES


def is_terminal_status(status: LifecycleEventStatus | str) -> bool:
    return LifecycleEventStatus(status) in TERMINAL_STATUSES


def is_scheduled_only_status(status: LifecycleEventStatus | str) -> bool:
    return LifecycleEventStatus(status) in SCHEDULED_ONLY_STATUSES
