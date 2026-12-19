"""Fixing progress summary model and completion checks (Section 30.3 & 30.4)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .accepted import get_accepted_fixings
from .enums import FixingCompletenessStatus
from .final import is_final_fixing_available
from .fixing_record import FixingRecord
from .fixing_requirement import FixingRequirement
from .fixing_series import FixingSeries
from .missing import get_missing_fixings
from .preliminary import get_preliminary_fixings
from .realised import (
    get_known_average,
    get_realised_weight,
    get_realised_weighted_sum,
)
from .rejected import get_rejected_entries
from .remaining import get_pending_fixings, get_remaining_fixings, get_remaining_weight

__all__ = (
    "FixingProgress",
    "get_fixing_progress",
    "is_fixing_complete",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class FixingProgress:
    """Comprehensive progress snapshot of a fixing series (Section 30.3)."""

    expected_count: int
    accepted_count: int
    pending_count: int
    missing_count: int
    rejected_count: int
    preliminary_count: int
    final_count: int
    realised_weight: Decimal
    remaining_weight: Decimal
    realised_weighted_sum: Decimal
    total_weight: Decimal
    known_average: Decimal | None
    accepted_observations: tuple[FixingRecord, ...]
    outstanding_requirements: tuple[FixingRequirement, ...]
    completeness_status: FixingCompletenessStatus


def get_fixing_progress(series: FixingSeries) -> FixingProgress:
    """Build a :class:`FixingProgress` summary from a resolved :class:`FixingSeries`."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")

    accepted_obs = get_accepted_fixings(series)
    pending_reqs = get_pending_fixings(series)
    missing_reqs = get_missing_fixings(series)
    rejected_entries = get_rejected_entries(series)
    prelim_obs = get_preliminary_fixings(series)
    outstanding_reqs = get_remaining_fixings(series)
    final_count = sum(1 for e in series.entries if e.is_final)

    if series.expected_count == 0 or len(accepted_obs) == 0:
        if missing_reqs or rejected_entries:
            status = FixingCompletenessStatus.INCOMPLETE_MISSING
        else:
            status = FixingCompletenessStatus.UNSTARTED
    elif len(accepted_obs) == series.expected_count:
        status = (
            FixingCompletenessStatus.COMPLETE_FINAL
            if final_count == series.expected_count
            else FixingCompletenessStatus.COMPLETE_PRELIMINARY
        )
    elif missing_reqs or rejected_entries:
        status = FixingCompletenessStatus.INCOMPLETE_MISSING
    else:
        status = FixingCompletenessStatus.PARTIAL

    return FixingProgress(
        expected_count=series.expected_count,
        accepted_count=len(accepted_obs),
        pending_count=len(pending_reqs),
        missing_count=len(missing_reqs),
        rejected_count=len(rejected_entries),
        preliminary_count=len(prelim_obs),
        final_count=final_count,
        realised_weight=get_realised_weight(series),
        remaining_weight=get_remaining_weight(series),
        realised_weighted_sum=get_realised_weighted_sum(series),
        total_weight=series.total_weight,
        known_average=get_known_average(series),
        accepted_observations=accepted_obs,
        outstanding_requirements=outstanding_reqs,
        completeness_status=status,
    )


def is_fixing_complete(series: FixingSeries, *, require_final: bool = False) -> bool:
    """Return True if all required fixings are accepted (and all FINAL when ``require_final=True``)."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    if not series.entries:
        return False
    if require_final:
        return is_final_fixing_available(series)
    return all(entry.is_accepted for entry in series.entries)
