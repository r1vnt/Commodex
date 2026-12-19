"""Stale-data treatment integration for missing-data pipelines (Section 39)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from enum import StrEnum

from .types import DataSlot, MissingDataCause, MissingDataError

__all__ = (
    "StaleDataTreatment",
    "handle_stale_slots",
)


class StaleDataTreatment(StrEnum):
    """How stale observations are treated prior to missing-data resolution."""

    TREAT_AS_MISSING = "treat_as_missing"
    RETAIN_WITH_FLAG = "retain_with_flag"
    REJECT = "reject"


def handle_stale_slots(
    slots: Sequence[DataSlot],
    *,
    treatment: StaleDataTreatment | str = StaleDataTreatment.TREAT_AS_MISSING,
) -> tuple[DataSlot, ...]:
    """Normalise stale slots according to ``treatment`` without silently pretending stale values are fresh."""
    t = treatment if isinstance(treatment, StaleDataTreatment) else StaleDataTreatment(str(treatment))
    seq = tuple(slots)

    if t is StaleDataTreatment.REJECT:
        stale_ids = [s.slot_id for s in seq if s.is_stale]
        if stale_ids:
            raise MissingDataError(f"Stale observations rejected: {', '.join(stale_ids)}")
        return seq

    if t is StaleDataTreatment.RETAIN_WITH_FLAG:
        return seq

    out: list[DataSlot] = []
    for s in seq:
        if s.is_stale:
            out.append(replace(s, value=None, cause=MissingDataCause.STALE))
        else:
            out.append(s)
    return tuple(out)
