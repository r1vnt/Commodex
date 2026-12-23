"""Component statuses, unresolved requirements and diagnostics for forward resolution.

Every resolution component (periods, quantities, flexibility, pricing,
delivery, settlement, lifecycle, exposures) carries its own
:class:`ComponentStatus`, so a forward whose floating price is still open can
report a fully resolved delivery schedule and a known minimum quantity.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from ..exceptions import ForwardValidationError


def _text(value, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ForwardValidationError(f"{name} must be non-empty text")
    return value.strip()


class ComponentStatus(StrEnum):
    """How far one component is determined at the resolution cutoff."""

    RESOLVED = "resolved"
    PARTIAL = "partial"
    UNRESOLVED = "unresolved"
    NOT_APPLICABLE = "not_applicable"
    INACTIVE = "inactive"


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class RequirementKind(StrEnum):
    OBSERVATION = "observation"
    ELECTION = "election"
    MEASUREMENT = "measurement"
    CONDITION = "condition"
    EVENT = "event"
    FX_FIXING = "fx_fixing"
    INPUT = "input"


@dataclass(frozen=True, slots=True, kw_only=True)
class Requirement:
    """Something resolution still needs, and which component is waiting for it."""

    requirement_id: str
    component: str
    kind: RequirementKind
    description: str
    leg_id: str | None = None
    due: date | None = None

    def __post_init__(self):
        for name in ("requirement_id", "component", "description"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        object.__setattr__(self, "kind", RequirementKind(self.kind))
        if self.leg_id is not None:
            object.__setattr__(self, "leg_id", _text(self.leg_id, "leg_id"))
        if self.due is not None and type(self.due) is not date:
            raise ForwardValidationError("due must be a date")


@dataclass(frozen=True, slots=True, kw_only=True)
class Diagnostic:
    """An observation about the resolution that is not itself a missing input."""

    code: str
    message: str
    component: str
    severity: Severity = Severity.INFO
    leg_id: str | None = None

    def __post_init__(self):
        for name in ("code", "message", "component"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        object.__setattr__(self, "severity", Severity(self.severity))


def overall_status(statuses: Iterable[ComponentStatus]) -> ComponentStatus:
    """Resolved only when every applicable component is resolved."""
    relevant = [ComponentStatus(s) for s in statuses
                if ComponentStatus(s) not in (ComponentStatus.NOT_APPLICABLE, ComponentStatus.INACTIVE)]
    if not relevant:
        return ComponentStatus.NOT_APPLICABLE
    if all(s is ComponentStatus.RESOLVED for s in relevant):
        return ComponentStatus.RESOLVED
    if all(s is ComponentStatus.UNRESOLVED for s in relevant):
        return ComponentStatus.UNRESOLVED
    return ComponentStatus.PARTIAL


__all__ = ["ComponentStatus", "Diagnostic", "Requirement", "RequirementKind", "Severity", "overall_status"]
