"""Diagnostics raised while resolving an instrument, shared by every family.

A diagnostic names the resolution step that raised it, so a consumer can
tell, for example, a missing fixing from an unreported volume. Each step
also records its own :class:`ComponentStatus`, so parts of an instrument
resolve independently. Futures and swaps re-export these types.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

__all__ = ["ComponentStatus", "Diagnostic", "Severity"]


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"  # resolved, but something deserves attention
    UNRESOLVED = "unresolved"  # a component could not be resolved from what is known


class ComponentStatus(StrEnum):
    RESOLVED = "resolved"
    PARTIAL = "partial"  # resolved as far as the known records allow
    UNRESOLVED = "unresolved"
    NOT_APPLICABLE = "not_applicable"  # e.g. margin without a holding, delivery for a cash contract


@dataclass(frozen=True, slots=True, kw_only=True)
class Diagnostic:
    step: str
    code: str
    message: str
    severity: Severity = Severity.INFO
    leg_id: str | None = None  # set where the diagnostic concerns one leg or period
    period_id: str | None = None
