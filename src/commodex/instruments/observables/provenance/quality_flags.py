"""Structured provenance quality flags and aggregation (Section 40)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from .types import _opt_text, _opt_utc

__all__ = (
    "QualityFlagSeverity",
    "QualityFlag",
    "QualityFlagSummary",
    "summarize_quality_flags",
)


class QualityFlagSeverity(StrEnum):
    """Severity of a data-quality flag attached to an observation."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True, slots=True, kw_only=True)
class QualityFlag:
    """Immutable source or validation quality flag attached to an observation."""

    code: str
    severity: QualityFlagSeverity | str = QualityFlagSeverity.WARNING
    message: str
    source_reference: str | None = None
    flagged_at: datetime | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", _text(self.code, "code"))
        sev = (
            self.severity
            if isinstance(self.severity, QualityFlagSeverity)
            else QualityFlagSeverity(str(self.severity))
        )
        object.__setattr__(self, "severity", sev)
        object.__setattr__(self, "message", _text(self.message, "message"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(self, "flagged_at", _opt_utc(self.flagged_at, "flagged_at"))


@dataclass(frozen=True, slots=True, kw_only=True)
class QualityFlagSummary:
    """Summary counts across a sequence of :class:`QualityFlag` records."""

    total_flags: int
    error_count: int
    warning_count: int
    info_count: int
    codes: tuple[str, ...]
    has_blocking_errors: bool


def summarize_quality_flags(flags: Sequence[QualityFlag]) -> QualityFlagSummary:
    """Summarize counts and error status across ``flags``."""
    seq = tuple(flags)
    for f in seq:
        if not isinstance(f, QualityFlag):
            raise TypeError("All flags must be QualityFlag instances")
    errs = sum(1 for f in seq if f.severity is QualityFlagSeverity.ERROR)
    warns = sum(1 for f in seq if f.severity is QualityFlagSeverity.WARNING)
    infos = sum(1 for f in seq if f.severity is QualityFlagSeverity.INFO)
    return QualityFlagSummary(
        total_flags=len(seq),
        error_count=errs,
        warning_count=warns,
        info_count=infos,
        codes=tuple(sorted({f.code for f in seq})),
        has_blocking_errors=errs > 0,
    )
