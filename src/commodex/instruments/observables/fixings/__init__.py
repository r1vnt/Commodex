"""Fixing infrastructure package (Section 30).

Provides fixing requirements, provider-supplied fixing records, point-in-time fixing
resolution, weighted/unweighted partial fixing decomposition, progress tracking,
corrections, reconciliation, and settlement-readiness validation for swaps and options.
"""

from __future__ import annotations

from .accepted import get_accepted_entries, get_accepted_fixings
from .available import get_available_fixings
from .base import FixingProviderProtocol, InMemoryFixingProvider
from .corrections import (
    FixingCorrection,
    apply_fixing_correction,
    get_corrected_fixings,
)
from .enums import (
    FixingClassification,
    FixingCompletenessStatus,
    FixingRejectionReason,
    PreliminaryAcceptancePolicy,
)
from .expected import get_expected_fixings
from .final import get_final_fixings, is_final_fixing_available
from .fixing_progress import FixingProgress, get_fixing_progress, is_fixing_complete
from .fixing_record import FixingRecord, create_fixing_record
from .fixing_requirement import FixingRequirement, generate_fixing_requirements
from .fixing_resolution import resolve_fixing, resolve_fixing_series
from .fixing_schedule import FixingScheduleBinding, build_fixing_schedule
from .fixing_series import FixingSeries, RejectedCandidate, ResolvedFixingEntry
from .missing import get_missing_fixings
from .partial import PartialFixingScenario, compute_partial_fixing_scenario
from .preliminary import get_preliminary_fixings, promote_preliminary_to_final
from .realised import (
    get_known_average,
    get_realised_weight,
    get_realised_weight_total,
    get_realised_weighted_sum,
)
from .reconciliation import (
    FixingReconciliationBreak,
    FixingReconciliationReport,
    reconcile_fixing_series,
)
from .rejected import get_rejected_entries, get_rejected_fixings
from .remaining import (
    get_pending_fixings,
    get_remaining_fixings,
    get_remaining_weight,
    get_remaining_weight_total,
)
from .types import FixingResolutionContext
from .validation import (
    FixingValidationIssue,
    FixingValidationResult,
    validate_fixing_requirements,
    validate_fixing_series_for_settlement,
    validate_not_hypothetical_settlement,
)

__all__ = (
    # enums & context
    "FixingClassification",
    "FixingRejectionReason",
    "FixingCompletenessStatus",
    "PreliminaryAcceptancePolicy",
    "FixingResolutionContext",
    # provider & core models
    "FixingProviderProtocol",
    "InMemoryFixingProvider",
    "FixingRequirement",
    "generate_fixing_requirements",
    "FixingRecord",
    "create_fixing_record",
    "FixingScheduleBinding",
    "build_fixing_schedule",
    "RejectedCandidate",
    "ResolvedFixingEntry",
    "FixingSeries",
    # resolution
    "resolve_fixing",
    "resolve_fixing_series",
    # views & queries (Section 30.4)
    "get_expected_fixings",
    "get_available_fixings",
    "get_accepted_entries",
    "get_accepted_fixings",
    "get_rejected_entries",
    "get_rejected_fixings",
    "get_missing_fixings",
    "get_preliminary_fixings",
    "promote_preliminary_to_final",
    "get_final_fixings",
    "is_final_fixing_available",
    "FixingCorrection",
    "apply_fixing_correction",
    "get_corrected_fixings",
    "get_realised_weight_total",
    "get_realised_weight",
    "get_realised_weighted_sum",
    "get_known_average",
    "get_pending_fixings",
    "get_remaining_fixings",
    "get_remaining_weight_total",
    "get_remaining_weight",
    # partial, progress, reconciliation, validation
    "PartialFixingScenario",
    "compute_partial_fixing_scenario",
    "FixingProgress",
    "get_fixing_progress",
    "is_fixing_complete",
    "FixingReconciliationBreak",
    "FixingReconciliationReport",
    "reconcile_fixing_series",
    "FixingValidationIssue",
    "FixingValidationResult",
    "validate_fixing_requirements",
    "validate_fixing_series_for_settlement",
    "validate_not_hypothetical_settlement",
)
