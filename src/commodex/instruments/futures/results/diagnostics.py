"""Diagnostics raised while resolving a future.

A diagnostic names the resolution step that raised it, so a consumer can
tell an incomplete settlement chain from an unvalued margin balance.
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
