"""Observation provenance, derived lineage reconstruction, attribution, and declarative licence metadata (Section 40)."""

from __future__ import annotations

from .attribution import AttributionRecord, merge_attributions
from .audit import ProvenanceAuditRecord, build_provenance_audit_record
from .base import BaseProvenanceTracker, ProvenanceCarrierProtocol
from .derivation import DerivationProvenance, build_derivation_provenance
from .licence_metadata import LicenceMetadata, UsageScopeTag
from .lineage import (
    ExcludedObservationRef,
    LineageInputRef,
    ObservationLineage,
    reconstruct_lineage_summary,
)
from .methodology import MethodologyMetadata
from .provider import ProviderIdentity
from .quality_flags import (
    QualityFlag,
    QualityFlagSeverity,
    QualityFlagSummary,
    summarize_quality_flags,
)
from .source import ObservationSource
from .transformation_history import TransformationHistory, TransformationStep
from .types import ObservationProvenance, ProviderCategory, VerificationStatus
from .validation import (
    ProvenanceValidationIssue,
    ProvenanceValidationReport,
    validate_derivation_provenance,
    validate_lineage,
    validate_provenance,
)
from .verification import VerificationRecord, is_verified

__all__ = (
    # Core types & interfaces (Section 40.1)
    "VerificationStatus",
    "ProviderCategory",
    "ObservationProvenance",
    "ProvenanceCarrierProtocol",
    "BaseProvenanceTracker",
    # Source, provider, methodology & attribution
    "ObservationSource",
    "ProviderIdentity",
    "MethodologyMetadata",
    "AttributionRecord",
    "merge_attributions",
    # Licence metadata, quality flags & verification
    "UsageScopeTag",
    "LicenceMetadata",
    "QualityFlagSeverity",
    "QualityFlag",
    "QualityFlagSummary",
    "summarize_quality_flags",
    "VerificationRecord",
    "is_verified",
    # Transformation history, lineage & derivation (Section 40.2)
    "TransformationStep",
    "TransformationHistory",
    "LineageInputRef",
    "ExcludedObservationRef",
    "ObservationLineage",
    "reconstruct_lineage_summary",
    "DerivationProvenance",
    "build_derivation_provenance",
    # Audit & validation
    "ProvenanceAuditRecord",
    "build_provenance_audit_record",
    "ProvenanceValidationIssue",
    "ProvenanceValidationReport",
    "validate_provenance",
    "validate_lineage",
    "validate_derivation_provenance",
)
