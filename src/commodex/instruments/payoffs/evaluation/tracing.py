"""Stage-by-stage audit tracing across the 7-step Section 34.2 evaluation pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from ...specifications.identifiers import _text
from ..types import _req_utc
from .types import EvaluationBackendKind, EvaluationOutcome

__all__ = (
    "TraceStageEntry",
    "EvaluationTraceRecord",
    "EvaluationTracer",
    "get_evaluation_trace",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TraceStageEntry:
    """Single stage recorded during payoff evaluation."""

    stage_name: str
    status: str  # "ok", "skipped", "partial", "unresolved", "error"
    detail: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class EvaluationTraceRecord:
    """Immutable audit trail for a single evaluation run (Section 34.2 & 34.3)."""

    payoff_id: str
    backend: EvaluationBackendKind
    recorded_at: datetime
    context_fingerprint: str | None = None
    stages: tuple[TraceStageEntry, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "payoff_id", _text(self.payoff_id, "payoff_id"))
        b = self.backend if isinstance(self.backend, EvaluationBackendKind) else EvaluationBackendKind(str(self.backend))
        object.__setattr__(self, "backend", b)
        object.__setattr__(self, "recorded_at", _req_utc(self.recorded_at, "recorded_at"))
        object.__setattr__(self, "stages", tuple(self.stages))

    @property
    def stage_names(self) -> tuple[str, ...]:
        return tuple(s.stage_name for s in self.stages)


class EvaluationTracer:
    """Lightweight single-run collector producing an immutable :class:`EvaluationTraceRecord`."""

    def __init__(
        self,
        *,
        payoff_id: str,
        backend: EvaluationBackendKind,
        recorded_at: datetime | None = None,
        context_fingerprint: str | None = None,
    ) -> None:
        self._payoff_id = payoff_id
        self._backend = backend
        self._recorded_at = recorded_at or datetime(1970, 1, 1, tzinfo=timezone.utc)
        self._context_fingerprint = context_fingerprint
        self._stages: list[TraceStageEntry] = []

    def record(self, stage_name: str, status: str = "ok", detail: str = "") -> None:
        self._stages.append(TraceStageEntry(stage_name=stage_name, status=status, detail=detail))

    def freeze(self) -> EvaluationTraceRecord:
        return EvaluationTraceRecord(
            payoff_id=self._payoff_id,
            backend=self._backend,
            recorded_at=self._recorded_at,
            context_fingerprint=self._context_fingerprint,
            stages=tuple(self._stages),
        )


def get_evaluation_trace(outcome: EvaluationOutcome) -> EvaluationTraceRecord | None:
    """Return the :class:`EvaluationTraceRecord` attached to an :class:`EvaluationOutcome` (Section 34.3)."""
    if not isinstance(outcome, EvaluationOutcome):
        raise TypeError(f"Expected EvaluationOutcome, got {type(outcome).__name__}")
    return outcome.trace
