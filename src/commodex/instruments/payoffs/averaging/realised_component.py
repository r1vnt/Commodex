"""Realised averaging component reusing observables.fixings.realised (Section 9.4)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...observables.fixings.fixing_series import FixingSeries
from ...observables.fixings.realised import (
    get_known_average,
    get_realised_weight,
    get_realised_weight_total,
    get_realised_weighted_sum,
)

__all__ = (
    "FixingFinalityRecord",
    "RealisedAverageComponent",
    "extract_realised_component",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class FixingFinalityRecord:
    """Per-fixing finality and revision status preserved for audit and settlement checks."""

    requirement_id: str
    classification: str
    record_id: str | None
    status: str | None
    revision: int | None
    is_final: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class RealisedAverageComponent:
    """Realised component of a partially or fully observed averaging schedule (Section 9.4).

    Note: ``known_only_average`` is strictly informational and MUST NOT be mistaken for
    the final contractual average when ``outstanding_weight > 0``.
    """

    realised_weighted_sum: Decimal
    realised_weight: Decimal
    realised_weight_fraction: Decimal
    accepted_count: int
    known_only_average: Decimal | None
    finality_records: tuple[FixingFinalityRecord, ...]
    all_accepted_final: bool


def extract_realised_component(series: FixingSeries) -> RealisedAverageComponent:
    """Extract the realised weighted sum, realised weight, and per-fixing finality from a :class:`FixingSeries`."""
    if not isinstance(series, FixingSeries):
        raise TypeError(f"Expected FixingSeries (got {type(series).__name__})")

    finality: list[FixingFinalityRecord] = []
    accepted_count = 0
    for entry in series.entries:
        if entry.is_accepted and entry.accepted_record is not None:
            accepted_count += 1
            rec = entry.accepted_record
            finality.append(
                FixingFinalityRecord(
                    requirement_id=entry.requirement.requirement_id,
                    classification=entry.classification.value,
                    record_id=rec.fixing_id,
                    status=rec.status.value,
                    revision=rec.revision,
                    is_final=entry.is_final,
                )
            )

    return RealisedAverageComponent(
        realised_weighted_sum=get_realised_weighted_sum(series),
        realised_weight=get_realised_weight_total(series),
        realised_weight_fraction=get_realised_weight(series),
        accepted_count=accepted_count,
        known_only_average=get_known_average(series),
        finality_records=tuple(finality),
        all_accepted_final=all(f.is_final for f in finality) if finality else False,
    )
