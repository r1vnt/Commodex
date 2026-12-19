"""Fingerprinted provenance audit records (Section 40)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ...specifications.identifiers import _text
from .licence_metadata import LicenceMetadata
from .lineage import ObservationLineage
from .quality_flags import QualityFlag, QualityFlagSummary, summarize_quality_flags
from .types import ObservationProvenance, _stable_fingerprint
from .verification import VerificationRecord

__all__ = (
    "ProvenanceAuditRecord",
    "build_provenance_audit_record",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ProvenanceAuditRecord:
    """Immutable, SHA-256 fingerprinted provenance audit snapshot for an observation."""

    observation_id: str
    provenance: ObservationProvenance
    lineage: ObservationLineage | None = None
    verification: VerificationRecord | None = None
    quality_flags: tuple[QualityFlag, ...] = ()
    quality_summary: QualityFlagSummary
    licence: LicenceMetadata | None = None
    audit_fingerprint: str = ""

    def __post_init__(self) -> None:
        oid = _text(self.observation_id, "observation_id")
        object.__setattr__(self, "observation_id", oid)
        if not isinstance(self.provenance, ObservationProvenance):
            raise TypeError("provenance must be an ObservationProvenance")
        fp = _stable_fingerprint(
            {
                "observation_id": oid,
                "provenance_fingerprint": self.provenance.fingerprint,
                "lineage_fingerprint": self.lineage.lineage_fingerprint if self.lineage is not None else None,
                "verification_id": self.verification.verification_id if self.verification is not None else None,
                "quality_codes": list(self.quality_summary.codes),
                "licence_reference": self.licence.licence_reference if self.licence is not None else None,
            }
        )
        object.__setattr__(self, "audit_fingerprint", fp)


def build_provenance_audit_record(
    *,
    observation_id: str,
    provenance: ObservationProvenance,
    lineage: ObservationLineage | None = None,
    verification: VerificationRecord | None = None,
    quality_flags: Sequence[QualityFlag] = (),
    licence: LicenceMetadata | None = None,
) -> ProvenanceAuditRecord:
    """Assemble a deterministic :class:`ProvenanceAuditRecord`."""
    flags = tuple(quality_flags)
    return ProvenanceAuditRecord(
        observation_id=observation_id,
        provenance=provenance,
        lineage=lineage,
        verification=verification,
        quality_flags=flags,
        quality_summary=summarize_quality_flags(flags),
        licence=licence,
    )
