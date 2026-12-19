"""Structured diagnostics for payoff evaluation results (Section 33.2)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..types import _freeze_mapping

__all__ = (
    "DiagnosticSeverity",
    "PayoffDiagnostic",
)


class DiagnosticSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffDiagnostic:
    """Structured audit/diagnostic entry attached to a :class:`PayoffResult`."""

    code: str
    message: str
    severity: DiagnosticSeverity = DiagnosticSeverity.INFO
    leg_id: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", _text(self.code, "code"))
        object.__setattr__(self, "message", _text(self.message, "message"))
        sev = self.severity if isinstance(self.severity, DiagnosticSeverity) else DiagnosticSeverity(str(self.severity))
        object.__setattr__(self, "severity", sev)
        if self.leg_id is not None:
            object.__setattr__(self, "leg_id", _text(self.leg_id, "leg_id"))
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata, "metadata"))
