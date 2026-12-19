"""Resolved fixing entry and immutable fixing series container (Section 30)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from ...specifications.identifiers import _text
from .enums import FixingClassification, FixingRejectionReason
from .fixing_record import FixingRecord
from .fixing_requirement import FixingRequirement

__all__ = (
    "RejectedCandidate",
    "ResolvedFixingEntry",
    "FixingSeries",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class RejectedCandidate:
    """Audit record for a supplied fixing candidate that failed contractual acceptance."""

    record: FixingRecord
    reason: FixingRejectionReason
    detail: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedFixingEntry:
    """Resolution outcome for one :class:`FixingRequirement` as of an explicit point in time."""

    requirement: FixingRequirement
    classification: FixingClassification
    accepted_record: FixingRecord | None = None
    available_records: tuple[FixingRecord, ...] = ()
    rejected_candidates: tuple[RejectedCandidate, ...] = ()

    @property
    def is_accepted(self) -> bool:
        return self.accepted_record is not None and self.classification in (
            FixingClassification.ACCEPTED,
            FixingClassification.PRELIMINARY,
            FixingClassification.FINAL,
            FixingClassification.CORRECTED,
            FixingClassification.SUBSTITUTED,
        )

    @property
    def is_final(self) -> bool:
        return self.accepted_record is not None and self.accepted_record.is_final and self.is_accepted

    @property
    def is_preliminary(self) -> bool:
        return self.accepted_record is not None and self.accepted_record.is_preliminary and self.is_accepted

    @property
    def is_missing(self) -> bool:
        return self.classification is FixingClassification.MISSING

    @property
    def is_pending(self) -> bool:
        return self.classification is FixingClassification.PENDING

    @property
    def is_rejected(self) -> bool:
        return self.classification is FixingClassification.REJECTED


@dataclass(frozen=True, slots=True, kw_only=True)
class FixingSeries:
    """Immutable resolved fixing series across all required observations of an instrument/leg."""

    series_id: str
    observable_reference: str
    as_of: date | datetime
    entries: tuple[ResolvedFixingEntry, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "series_id", _text(self.series_id, "series_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        items = tuple(self.entries)
        for e in items:
            if not isinstance(e, ResolvedFixingEntry):
                raise TypeError("All entries must be ResolvedFixingEntry instances")
        object.__setattr__(self, "entries", items)

    @property
    def total_weight(self) -> Decimal:
        return sum((e.requirement.weight for e in self.entries), _ZERO)

    @property
    def expected_count(self) -> int:
        return len(self.entries)
