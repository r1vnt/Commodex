"""Enumerations for fixing lifecycle classifications and acceptance policies (Section 30.1)."""

from __future__ import annotations

from enum import StrEnum

__all__ = (
    "FixingClassification",
    "FixingRejectionReason",
    "FixingCompletenessStatus",
    "PreliminaryAcceptancePolicy",
)


class FixingClassification(StrEnum):
    """Canonical fixing state classifications (Section 30.1)."""

    EXPECTED = "expected"
    AVAILABLE = "available"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    MISSING = "missing"
    PRELIMINARY = "preliminary"
    FINAL = "final"
    CORRECTED = "corrected"
    SUBSTITUTED = "substituted"
    PENDING = "pending"


class FixingRejectionReason(StrEnum):
    """Structured cause when an externally supplied fixing fails contractual validation."""

    OBSERVABLE_MISMATCH = "observable_mismatch"
    UNIT_MISMATCH = "unit_mismatch"
    CURRENCY_MISMATCH = "currency_mismatch"
    SOURCE_UNAUTHORIZED = "source_unauthorized"
    PRELIMINARY_NOT_PERMITTED = "preliminary_not_permitted"
    QUALITY_FLAG_REJECTED = "quality_flag_rejected"
    OUT_OF_RANGE = "out_of_range"
    NOT_YET_AVAILABLE_AS_OF = "not_yet_available_as_of"
    DUPLICATE_CONFLICT = "duplicate_conflict"
    WITHDRAWN = "withdrawn"
    CUSTOM = "custom"


class FixingCompletenessStatus(StrEnum):
    """Overall completion state of a fixing series."""

    UNSTARTED = "unstarted"
    PARTIAL = "partial"
    COMPLETE_PRELIMINARY = "complete_preliminary"
    COMPLETE_FINAL = "complete_final"
    INCOMPLETE_MISSING = "incomplete_missing"


class PreliminaryAcceptancePolicy(StrEnum):
    """Contractual policy governing preliminary (unfinalised) fixings."""

    ALLOW_FOR_PROVISIONAL = "allow_for_provisional"
    REJECT_PRELIMINARY = "reject_preliminary"
    ALLOW_ALL = "allow_all"
