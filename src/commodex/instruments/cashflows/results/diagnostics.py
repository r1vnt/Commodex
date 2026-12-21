"""Structured missing inputs, warnings, conflicts, and evaluation trace diagnostics for cashflow results."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..identifiers import CashFlowId, ObligationId

__all__ = (
    "DiagnosticSeverity",
    "ConflictKind",
    "DiagnosticMessage",
    "CashFlowConflict",
    "TraceStep",
    "CashFlowDiagnostics",
)


class DiagnosticSeverity(StrEnum):
    """Severity level for cashflow diagnostic messages."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class ConflictKind(StrEnum):
    """Category of contractual, data, currency, or reconciliation conflict."""

    CURRENCY_CONFLICT = "currency_conflict"
    DUPLICATE_CASHFLOW = "duplicate_cashflow"
    DUPLICATE_PAYMENT = "duplicate_payment"
    NETTING_INCOMPATIBILITY = "netting_incompatibility"
    REVISION_CONFLICT = "revision_conflict"
    AMOUNT_DISCREPANCY = "amount_discrepancy"
    DATE_DISCREPANCY = "date_discrepancy"
    COUNTERPARTY_DISCREPANCY = "counterparty_discrepancy"
    CONTRACTUAL_RESTRICTION = "contractual_restriction"
    OTHER = "other"


@dataclass(frozen=True, slots=True, kw_only=True)
class DiagnosticMessage:
    """Single structured diagnostic or warning message."""

    code: str
    severity: DiagnosticSeverity
    message: str
    cashflow_id: CashFlowId | None = None
    obligation_id: ObligationId | None = None
    attributes: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", _text(self.code, "code"))
        sev = (
            self.severity
            if isinstance(self.severity, DiagnosticSeverity)
            else DiagnosticSeverity(str(self.severity))
        )
        object.__setattr__(self, "severity", sev)
        object.__setattr__(self, "message", _text(self.message, "message"))
        if self.cashflow_id is not None and not isinstance(self.cashflow_id, CashFlowId):
            object.__setattr__(self, "cashflow_id", CashFlowId(str(self.cashflow_id)))
        if self.obligation_id is not None and not isinstance(self.obligation_id, ObligationId):
            object.__setattr__(self, "obligation_id", ObligationId(str(self.obligation_id)))
        object.__setattr__(
            self,
            "attributes",
            MappingProxyType({str(k): v for k, v in sorted(self.attributes.items(), key=lambda kv: str(kv[0]))})
            if self.attributes
            else MappingProxyType({}),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class CashFlowConflict:
    """Explicit record of a conflict detected during generation, netting, invoicing, or reconciliation."""

    conflict_id: str
    kind: ConflictKind
    description: str
    cashflow_ids: tuple[CashFlowId, ...] = ()
    obligation_ids: tuple[ObligationId, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "conflict_id", _text(self.conflict_id, "conflict_id"))
        k = self.kind if isinstance(self.kind, ConflictKind) else ConflictKind(str(self.kind))
        object.__setattr__(self, "kind", k)
        object.__setattr__(self, "description", _text(self.description, "description"))
        object.__setattr__(
            self,
            "cashflow_ids",
            tuple(c if isinstance(c, CashFlowId) else CashFlowId(str(c)) for c in self.cashflow_ids),
        )
        object.__setattr__(
            self,
            "obligation_ids",
            tuple(o if isinstance(o, ObligationId) else ObligationId(str(o)) for o in self.obligation_ids),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class TraceStep:
    """Deterministic audit trace entry capturing an evaluation, conversion, rounding, or matching step."""

    stage: str
    detail: str
    timestamp: datetime | None = None
    cashflow_id: CashFlowId | None = None
    inputs: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    outputs: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "stage", _text(self.stage, "stage"))
        object.__setattr__(self, "detail", _text(self.detail, "detail"))
        if self.timestamp is not None:
            ts = self.timestamp.value if isinstance(self.timestamp, UTCTimestamp) else UTCTimestamp(self.timestamp).value
            object.__setattr__(self, "timestamp", ts)
        if self.cashflow_id is not None and not isinstance(self.cashflow_id, CashFlowId):
            object.__setattr__(self, "cashflow_id", CashFlowId(str(self.cashflow_id)))
        object.__setattr__(
            self,
            "inputs",
            MappingProxyType({str(k): v for k, v in sorted(self.inputs.items(), key=lambda kv: str(kv[0]))})
            if self.inputs
            else MappingProxyType({}),
        )
        object.__setattr__(
            self,
            "outputs",
            MappingProxyType({str(k): v for k, v in sorted(self.outputs.items(), key=lambda kv: str(kv[0]))})
            if self.outputs
            else MappingProxyType({}),
        )


@dataclass(frozen=True, kw_only=True)
class CashFlowDiagnostics:
    """Aggregated missing inputs, warnings, errors, conflicts, and trace log for any cashflow result."""

    missing_inputs: tuple[str, ...] = ()
    messages: tuple[DiagnosticMessage, ...] = ()
    conflicts: tuple[CashFlowConflict, ...] = ()
    trace: tuple[TraceStep, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "missing_inputs", tuple(dict.fromkeys(str(x) for x in self.missing_inputs)))
        object.__setattr__(self, "messages", tuple(self.messages))
        object.__setattr__(self, "conflicts", tuple(self.conflicts))
        object.__setattr__(self, "trace", tuple(self.trace))

    @property
    def warnings(self) -> tuple[DiagnosticMessage, ...]:
        return tuple(m for m in self.messages if m.severity is DiagnosticSeverity.WARNING)

    @property
    def errors(self) -> tuple[DiagnosticMessage, ...]:
        return tuple(m for m in self.messages if m.severity is DiagnosticSeverity.ERROR)

    @property
    def has_issues(self) -> bool:
        return bool(self.missing_inputs or self.warnings or self.errors or self.conflicts)

    @classmethod
    def merge(cls, items: Sequence[CashFlowDiagnostics]) -> CashFlowDiagnostics:
        """Non-mutating merge of multiple :class:`CashFlowDiagnostics` instances."""
        missing: list[str] = []
        msgs: list[DiagnosticMessage] = []
        conflicts: list[CashFlowConflict] = []
        trace: list[TraceStep] = []
        for d in items:
            missing.extend(d.missing_inputs)
            msgs.extend(d.messages)
            conflicts.extend(d.conflicts)
            trace.extend(d.trace)
        return cls(
            missing_inputs=tuple(missing),
            messages=tuple(msgs),
            conflicts=tuple(conflicts),
            trace=tuple(trace),
        )
