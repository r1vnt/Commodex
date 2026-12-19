"""Pending, missing, rejected, and unfinalised observation state tracking (Section 35)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from .enums import (
    AcceptanceState,
    AvailabilityState,
    ContractualEligibilityState,
    FinalityState,
    RevisionState,
)
from .types import StateRequirementItem, _req_utc

__all__ = (
    "PendingObservationState",
    "extract_pending_state",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class PendingObservationState:
    """Breakdown of all outstanding informational requirements as of ``as_of``.

    Explicitly separates:
    - ``pending_items``: not yet observed/published;
    - ``overdue_pending_items``: pending items whose ``due_at`` is strictly earlier than ``as_of``;
    - ``missing_items``: explicitly missing/unavailable;
    - ``rejected_items``: supplied but rejected under contractual validation;
    - ``unvalidated_items``: available but not yet validated;
    - ``unresolved_eligibility_items``: contractual eligibility not yet established;
    - ``awaiting_finalisation_items``: accepted realised items that are still preliminary/provisional.
    """

    as_of: datetime
    pending_items: tuple[StateRequirementItem, ...]
    overdue_pending_items: tuple[StateRequirementItem, ...]
    missing_items: tuple[StateRequirementItem, ...]
    rejected_items: tuple[StateRequirementItem, ...]
    unvalidated_items: tuple[StateRequirementItem, ...]
    unresolved_eligibility_items: tuple[StateRequirementItem, ...]
    awaiting_finalisation_items: tuple[StateRequirementItem, ...]
    remaining_weight: Decimal

    @property
    def has_outstanding_requirements(self) -> bool:
        return bool(
            self.pending_items
            or self.missing_items
            or self.rejected_items
            or self.unvalidated_items
            or self.unresolved_eligibility_items
        )

    @property
    def has_blocking_defects(self) -> bool:
        return bool(self.missing_items or self.rejected_items or self.overdue_pending_items)

    @property
    def has_awaiting_finalisation(self) -> bool:
        return bool(self.awaiting_finalisation_items)


def extract_pending_state(
    items: Sequence[StateRequirementItem],
    *,
    as_of: datetime | UTCTimestamp,
) -> PendingObservationState:
    """Extract all pending, missing, rejected, unvalidated, and unfinalised items as of ``as_of``."""
    ts = _req_utc(as_of, "as_of")
    seq = tuple(items)
    for it in seq:
        if not isinstance(it, StateRequirementItem):
            raise TypeError("All items must be StateRequirementItem instances")

    pending: list[StateRequirementItem] = []
    overdue: list[StateRequirementItem] = []
    missing: list[StateRequirementItem] = []
    rejected: list[StateRequirementItem] = []
    unvalidated: list[StateRequirementItem] = []
    unresolved_elig: list[StateRequirementItem] = []
    awaiting_fin: list[StateRequirementItem] = []
    remaining_ids: set[str] = set()

    for it in seq:
        st = it.state
        if st.availability is AvailabilityState.PENDING:
            pending.append(it)
            remaining_ids.add(it.requirement_id)
            if it.due_at is not None and it.due_at < ts:
                overdue.append(it)
        elif st.availability is AvailabilityState.MISSING:
            missing.append(it)
            remaining_ids.add(it.requirement_id)

        if st.acceptance is AcceptanceState.REJECTED:
            rejected.append(it)
            remaining_ids.add(it.requirement_id)
        elif st.availability is AvailabilityState.AVAILABLE and st.acceptance is AcceptanceState.UNVALIDATED:
            unvalidated.append(it)
            remaining_ids.add(it.requirement_id)

        if st.contractual_eligibility is ContractualEligibilityState.UNRESOLVED:
            unresolved_elig.append(it)
            remaining_ids.add(it.requirement_id)

        if (
            st.availability is AvailabilityState.AVAILABLE
            and st.acceptance is AcceptanceState.ACCEPTED
            and st.contractual_eligibility is ContractualEligibilityState.ELIGIBLE
            and st.revision is not RevisionState.SUPERSEDED
            and st.finality in (FinalityState.PRELIMINARY, FinalityState.PROVISIONAL, None)
        ):
            awaiting_fin.append(it)

    rem_w = sum((i.weight for i in seq if i.requirement_id in remaining_ids), _ZERO)

    return PendingObservationState(
        as_of=ts,
        pending_items=tuple(pending),
        overdue_pending_items=tuple(overdue),
        missing_items=tuple(missing),
        rejected_items=tuple(rejected),
        unvalidated_items=tuple(unvalidated),
        unresolved_eligibility_items=tuple(unresolved_elig),
        awaiting_finalisation_items=tuple(awaiting_fin),
        remaining_weight=rem_w,
    )
