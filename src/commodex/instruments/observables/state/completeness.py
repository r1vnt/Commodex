"""Completeness assessment across required observations (Section 35.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from .enums import (
    AcceptanceState,
    AvailabilityState,
    CompletenessState,
    ContractualEligibilityState,
    FinalityState,
    ProvenanceState,
    RevisionState,
)
from .types import StateRequirementItem

__all__ = (
    "CompletenessAssessment",
    "evaluate_completeness",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


@dataclass(frozen=True, slots=True, kw_only=True)
class CompletenessAssessment:
    """Aggregate informational completeness across a collection of required observations.

    Distinguishes availability completeness, accepted/eligible provisional completeness,
    and strict final realised completeness so Lifecycle callers never conflate
    preliminary or estimated values with final contractual observations.
    """

    completeness: CompletenessState
    total_required: int
    available_count: int
    pending_count: int
    missing_count: int
    accepted_count: int
    rejected_count: int
    unvalidated_count: int
    preliminary_count: int
    provisional_count: int
    final_count: int
    eligible_count: int
    ineligible_count: int
    unresolved_eligibility_count: int
    realised_provenance_count: int
    non_realised_provenance_count: int
    corrected_count: int
    superseded_count: int
    satisfied_count: int
    final_satisfied_count: int
    total_weight: Decimal
    satisfied_weight: Decimal
    final_satisfied_weight: Decimal
    completion_ratio: Decimal
    final_completion_ratio: Decimal
    weighted_completion_ratio: Decimal
    require_final: bool
    require_realised_provenance: bool

    @property
    def is_complete(self) -> bool:
        return self.completeness is CompletenessState.COMPLETE

    @property
    def is_final_complete(self) -> bool:
        return self.total_required > 0 and self.final_satisfied_count == self.total_required


def _item_satisfies(
    item: StateRequirementItem,
    *,
    require_final: bool,
    require_realised_provenance: bool,
) -> bool:
    st = item.state
    if st.availability is not AvailabilityState.AVAILABLE:
        return False
    if st.acceptance is not AcceptanceState.ACCEPTED:
        return False
    if st.contractual_eligibility is not ContractualEligibilityState.ELIGIBLE:
        return False
    if st.revision is RevisionState.SUPERSEDED:
        return False
    if require_realised_provenance and not st.is_realised_provenance:
        return False
    if require_final and st.finality is not FinalityState.FINAL:
        return False
    return True


def evaluate_completeness(
    items: Sequence[StateRequirementItem],
    *,
    require_final: bool = False,
    require_realised_provenance: bool = True,
) -> CompletenessAssessment:
    """Evaluate aggregate informational completeness for ``items``."""
    seq = tuple(items)
    for it in seq:
        if not isinstance(it, StateRequirementItem):
            raise TypeError("All items must be StateRequirementItem instances")

    total = len(seq)
    avail = sum(1 for i in seq if i.state.availability is AvailabilityState.AVAILABLE)
    pend = sum(1 for i in seq if i.state.availability is AvailabilityState.PENDING)
    miss = sum(1 for i in seq if i.state.availability is AvailabilityState.MISSING)

    acc = sum(1 for i in seq if i.state.acceptance is AcceptanceState.ACCEPTED)
    rej = sum(1 for i in seq if i.state.acceptance is AcceptanceState.REJECTED)
    unval = sum(1 for i in seq if i.state.acceptance is AcceptanceState.UNVALIDATED)

    prelim = sum(1 for i in seq if i.state.finality is FinalityState.PRELIMINARY)
    prov_fin = sum(1 for i in seq if i.state.finality is FinalityState.PROVISIONAL)
    final = sum(1 for i in seq if i.state.finality is FinalityState.FINAL)

    elig = sum(1 for i in seq if i.state.contractual_eligibility is ContractualEligibilityState.ELIGIBLE)
    inelig = sum(1 for i in seq if i.state.contractual_eligibility is ContractualEligibilityState.INELIGIBLE)
    unres = sum(1 for i in seq if i.state.contractual_eligibility is ContractualEligibilityState.UNRESOLVED)

    realised = sum(1 for i in seq if i.state.is_realised_provenance)
    non_realised = sum(1 for i in seq if i.state.is_non_realised_provenance)

    corrected = sum(1 for i in seq if i.state.revision is RevisionState.CORRECTED)
    superseded = sum(1 for i in seq if i.state.revision is RevisionState.SUPERSEDED)

    sat_items = [
        i
        for i in seq
        if _item_satisfies(
            i,
            require_final=require_final,
            require_realised_provenance=require_realised_provenance,
        )
    ]
    final_sat_items = [
        i
        for i in seq
        if _item_satisfies(
            i,
            require_final=True,
            require_realised_provenance=require_realised_provenance,
        )
    ]

    sat_cnt = len(sat_items)
    final_sat_cnt = len(final_sat_items)

    total_w = sum((i.weight for i in seq), _ZERO)
    sat_w = sum((i.weight for i in sat_items), _ZERO)
    final_sat_w = sum((i.weight for i in final_sat_items), _ZERO)

    if total == 0:
        comp = CompletenessState.EMPTY
        comp_ratio = _ZERO
        final_ratio = _ZERO
        w_ratio = _ZERO
    else:
        if sat_cnt == 0:
            comp = CompletenessState.EMPTY
        elif sat_cnt == total:
            comp = CompletenessState.COMPLETE
        else:
            comp = CompletenessState.PARTIAL
        comp_ratio = Decimal(sat_cnt) / Decimal(total)
        final_ratio = Decimal(final_sat_cnt) / Decimal(total)
        w_ratio = (sat_w / total_w) if total_w > _ZERO else comp_ratio

    return CompletenessAssessment(
        completeness=comp,
        total_required=total,
        available_count=avail,
        pending_count=pend,
        missing_count=miss,
        accepted_count=acc,
        rejected_count=rej,
        unvalidated_count=unval,
        preliminary_count=prelim,
        provisional_count=prov_fin,
        final_count=final,
        eligible_count=elig,
        ineligible_count=inelig,
        unresolved_eligibility_count=unres,
        realised_provenance_count=realised,
        non_realised_provenance_count=non_realised,
        corrected_count=corrected,
        superseded_count=superseded,
        satisfied_count=sat_cnt,
        final_satisfied_count=final_sat_cnt,
        total_weight=total_w,
        satisfied_weight=sat_w,
        final_satisfied_weight=final_sat_w,
        completion_ratio=comp_ratio,
        final_completion_ratio=final_ratio,
        weighted_completion_ratio=w_ratio,
        require_final=require_final,
        require_realised_provenance=require_realised_provenance,
    )
