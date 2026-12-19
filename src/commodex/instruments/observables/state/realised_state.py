"""Realised observation state view isolating confirmed realised observations (Section 35)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from ....core.calendar.types import UTCTimestamp
from .enums import (
    AcceptanceState,
    AvailabilityState,
    CompletenessState,
    ContractualEligibilityState,
    FinalityState,
    RevisionState,
)
from .types import StateRequirementItem, _req_utc

__all__ = (
    "RealisedObservationState",
    "extract_realised_state",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class RealisedObservationState:
    """View of all confirmed realised observations within a requirement set.

    Strictly excludes ``ESTIMATED`` and ``SIMULATED`` observations and separates
    strictly ``FINAL`` realised observations from ``PRELIMINARY``/``PROVISIONAL`` ones.
    """

    as_of: datetime
    total_required: int
    realised_items: tuple[StateRequirementItem, ...]
    final_realised_items: tuple[StateRequirementItem, ...]
    non_final_realised_items: tuple[StateRequirementItem, ...]
    excluded_non_realised_items: tuple[StateRequirementItem, ...]
    realised_weight: Decimal
    final_realised_weight: Decimal
    total_weight: Decimal
    realised_ratio: Decimal
    final_realised_ratio: Decimal
    completeness: CompletenessState

    @property
    def has_only_final_realised(self) -> bool:
        return len(self.realised_items) > 0 and len(self.non_final_realised_items) == 0


def extract_realised_state(
    items: Sequence[StateRequirementItem],
    *,
    as_of: datetime | UTCTimestamp,
) -> RealisedObservationState:
    """Partition ``items`` to extract confirmed realised (observed/derived) observations."""
    ts = _req_utc(as_of, "as_of")
    seq = tuple(items)
    for it in seq:
        if not isinstance(it, StateRequirementItem):
            raise TypeError("All items must be StateRequirementItem instances")

    realised: list[StateRequirementItem] = []
    final_realised: list[StateRequirementItem] = []
    non_final_realised: list[StateRequirementItem] = []
    excluded_non_realised: list[StateRequirementItem] = []

    for it in seq:
        st = it.state
        if st.is_non_realised_provenance:
            excluded_non_realised.append(it)
            continue
        if (
            st.availability is AvailabilityState.AVAILABLE
            and st.acceptance is AcceptanceState.ACCEPTED
            and st.contractual_eligibility is ContractualEligibilityState.ELIGIBLE
            and st.revision is not RevisionState.SUPERSEDED
            and st.is_realised_provenance
        ):
            realised.append(it)
            if st.finality is FinalityState.FINAL:
                final_realised.append(it)
            else:
                non_final_realised.append(it)

    total = len(seq)
    total_w = sum((i.weight for i in seq), _ZERO)
    real_w = sum((i.weight for i in realised), _ZERO)
    final_w = sum((i.weight for i in final_realised), _ZERO)

    if total == 0 or len(realised) == 0:
        comp = CompletenessState.EMPTY
        real_ratio = _ZERO
        final_ratio = _ZERO
    elif len(realised) == total:
        comp = CompletenessState.COMPLETE
        real_ratio = Decimal("1")
        final_ratio = Decimal(len(final_realised)) / Decimal(total)
    else:
        comp = CompletenessState.PARTIAL
        real_ratio = Decimal(len(realised)) / Decimal(total)
        final_ratio = Decimal(len(final_realised)) / Decimal(total)

    return RealisedObservationState(
        as_of=ts,
        total_required=total,
        realised_items=tuple(realised),
        final_realised_items=tuple(final_realised),
        non_final_realised_items=tuple(non_final_realised),
        excluded_non_realised_items=tuple(excluded_non_realised),
        realised_weight=real_w,
        final_realised_weight=final_w,
        total_weight=total_w,
        realised_ratio=real_ratio,
        final_realised_ratio=final_ratio,
        completeness=comp,
    )
