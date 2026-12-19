"""Incremental additive interval quantities to cumulative running totals transformation (Section 32.1)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from ..enums import ObservationOrigin
from .types import (
    TransformableObservation,
    TransformationKind,
    TransformationProvenance,
    _exact_decimal,
)

__all__ = (
    "convert_incremental_to_cumulative",
)

_ZERO = Decimal("0")


def convert_incremental_to_cumulative(
    intervals: Sequence[TransformableObservation],
    *,
    id_prefix: str = "CUM",
    initial_offset: Decimal | int | str = _ZERO,
) -> tuple[TransformableObservation, ...]:
    """Accumulate additive interval quantities into a running cumulative series (rejects non-additive inputs)."""
    seq = tuple(intervals)
    if not seq:
        raise ValueError("intervals cannot be empty")
    unit = seq[0].unit
    ccy = seq[0].currency
    for item in seq:
        if not item.is_additive:
            raise ValueError(f"Cannot accumulate non-additive observation {item.observation_id!r}")
        if item.unit != unit:
            raise ValueError(f"Unit mismatch across incremental intervals: {unit!r} vs {item.unit!r}")
        if item.currency != ccy:
            raise ValueError(f"Currency mismatch across incremental intervals: {ccy!r} vs {item.currency!r}")

    running = _exact_decimal(initial_offset, "initial_offset")
    out: list[TransformableObservation] = []
    sources_so_far: list[TransformableObservation] = []
    for idx, item in enumerate(seq, start=1):
        running += item.value
        sources_so_far.append(item)
        prov = TransformationProvenance(
            transformation_kind=TransformationKind.INCREMENTAL_TO_CUMULATIVE,
            source_observation_ids=tuple(s.observation_id for s in sources_so_far),
            source_observations=tuple(sources_so_far),
            assumptions={"initial_offset": str(initial_offset), "step_count": idx},
        )
        out.append(
            TransformableObservation(
                observation_id=f"{id_prefix}_{idx}",
                value=running,
                unit=unit,
                currency=ccy,
                timestamp=item.timestamp,
                observation_date=item.observation_date,
                interval=item.interval,
                is_rate=False,
                is_additive=False,
                origin=ObservationOrigin.CALCULATED,
                status=item.status,
                provenance=prov,
            )
        )
    return tuple(out)
