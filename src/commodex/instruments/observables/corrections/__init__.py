"""Append-only corrections, revisions, withdrawals, restatements, and settlement-run reconciliation (Section 37)."""

from __future__ import annotations

from .audit import (
    RevisionAuditEntry,
    RevisionAuditTrail,
    build_revision_audit_trail,
)
from .base import BaseRevisionResolver, BaseRevisionStore
from .correction import CorrectionRecord, create_correction
from .impact_analysis import (
    AffectedRequirement,
    ObservationComparison,
    RequirementBinding,
    compare_observations,
    get_affected_requirements,
)
from .reconciliation import (
    RevisionReconciliationReport,
    RunStepDelta,
    reconcile_revision_runs,
)
from .restatement import RestatementRecord, create_restatement
from .revision import (
    RevisionIngestionResult,
    detect_revision_cycles,
    get_latest_observation,
    get_original_observation,
    record_revision,
)
from .revision_chain import RevisionChain, get_revision_chain
from .revision_policy import (
    RevisionResolutionResult,
    RevisionResolutionRule,
    resolve_revision,
)
from .supersession import (
    SupersessionLink,
    get_supersession_links,
    is_superseded,
    supersede_observation,
)
from .types import (
    ContractualRevisionPolicy,
    RevisionConflictError,
    RevisionConflictKind,
    RevisionCycleError,
    RevisionError,
    RevisionKind,
    RevisionRecord,
)
from .validation import (
    RevisionValidationIssue,
    RevisionValidationReport,
    validate_revision_chain,
)
from .withdrawal import WithdrawalRecord, is_withdrawn, withdraw_observation

__all__ = (
    # Core types, policies & exceptions (Section 37.1)
    "RevisionKind",
    "ContractualRevisionPolicy",
    "RevisionConflictKind",
    "RevisionError",
    "RevisionCycleError",
    "RevisionConflictError",
    "RevisionRecord",
    "BaseRevisionStore",
    "BaseRevisionResolver",
    # Ingestion & accessors (Section 37.2)
    "RevisionIngestionResult",
    "detect_revision_cycles",
    "record_revision",
    "get_original_observation",
    "get_latest_observation",
    # Correction, supersession, withdrawal & restatement
    "CorrectionRecord",
    "create_correction",
    "SupersessionLink",
    "supersede_observation",
    "is_superseded",
    "get_supersession_links",
    "WithdrawalRecord",
    "withdraw_observation",
    "is_withdrawn",
    "RestatementRecord",
    "create_restatement",
    # Revision chains & policies
    "RevisionChain",
    "get_revision_chain",
    "RevisionResolutionRule",
    "RevisionResolutionResult",
    "resolve_revision",
    # Impact analysis, reconciliation, audit & validation
    "ObservationComparison",
    "RequirementBinding",
    "AffectedRequirement",
    "compare_observations",
    "get_affected_requirements",
    "RunStepDelta",
    "RevisionReconciliationReport",
    "reconcile_revision_runs",
    "RevisionAuditEntry",
    "RevisionAuditTrail",
    "build_revision_audit_trail",
    "RevisionValidationIssue",
    "RevisionValidationReport",
    "validate_revision_chain",
)
