"""Observation verification records and status helpers (Section 40)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from .types import VerificationStatus, _opt_text, _req_utc

__all__ = (
    "VerificationRecord",
    "is_verified",
)

_VERIFIED_STATUSES = frozenset(
    {
        VerificationStatus.PROVIDER_CONFIRMED,
        VerificationStatus.INDEPENDENTLY_VERIFIED,
        VerificationStatus.AUDITED,
    }
)


@dataclass(frozen=True, slots=True, kw_only=True)
class VerificationRecord:
    """Immutable audit record of independent or provider verification of an observation."""

    verification_id: str
    observation_id: str
    status: VerificationStatus | str
    verified_by: str
    verified_at: datetime
    evidence_reference: str | None = None
    notes: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "verification_id", _text(self.verification_id, "verification_id"))
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        st = self.status if isinstance(self.status, VerificationStatus) else VerificationStatus(str(self.status))
        object.__setattr__(self, "status", st)
        object.__setattr__(self, "verified_by", _text(self.verified_by, "verified_by"))
        object.__setattr__(self, "verified_at", _req_utc(self.verified_at, "verified_at"))
        object.__setattr__(self, "evidence_reference", _opt_text(self.evidence_reference, "evidence_reference"))
        object.__setattr__(self, "notes", _opt_text(self.notes, "notes"))


def is_verified(subject: VerificationRecord | VerificationStatus | str) -> bool:
    """Return True if ``subject`` carries a confirmed/verified/audited status."""
    st = (
        subject.status
        if isinstance(subject, VerificationRecord)
        else (subject if isinstance(subject, VerificationStatus) else VerificationStatus(str(subject)))
    )
    return st in _VERIFIED_STATUSES
