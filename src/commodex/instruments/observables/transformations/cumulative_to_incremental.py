"""Cumulative meter readings to incremental interval volumes transformation (Section 32.1)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from ..enums import ObservationOrigin
from ..types import ObservationWindow
from .types import (
    TransformableObservation,
    TransformationKind,
    TransformationProvenance,
    _positive_decimal,
)

__all__ = (
    "convert_cumulative_to_incremental",
)

_ZERO = Decimal("0")


def convert_cumulative_to_incremental(
    readings: Sequence[TransformableObservation],
    *,
    id_prefix: str = "INC",
    rollover_capacity: Decimal | int | str | None = None,
) -> tuple[TransformableObservation, ...]:
    """Convert consecutive cumulative meter readings into interval incremental volumes.

    Rejects negative meter drops unless an explicit ``rollover_capacity`` is supplied.
    """
    seq = tuple(readings)
    if len(seq) < 2:
        raise ValueError("At least two cumulative readings are required to derive incremental volumes")

    cap = _positive_decimal(rollover_capacity, "rollover_capacity") if rollover_capacity is not None else None
    unit = seq[0].unit
    for r in seq[1:]:
        if r.unit != unit:
            raise ValueError(f"Unit mismatch across cumulative readings: {unit!r} vs {r.unit!r}")

    out: list[TransformableObservation] = []
    for idx in range(1, len(seq)):
        prev = seq[idx - 1]
        curr = seq[idx]
        raw_delta = curr.value - prev.value
        rolled_over = False
        if raw_delta < _ZERO:
            if cap is None:
                raise ValueError(
                    f"Cumulative meter dropped from {prev.value} ({prev.observation_id}) to "
                    f"{curr.value} ({curr.observation_id}) without rollover_capacity"
                )
            delta = (cap - prev.value) + curr.value
            rolled_over = True
        else:
            delta = raw_delta

        win = (
            ObservationWindow(start=prev.timestamp, end=curr.timestamp)
            if (prev.timestamp is not None and curr.timestamp is not None and curr.timestamp > prev.timestamp)
            else curr.interval
        )
        prov = TransformationProvenance(
            transformation_kind=TransformationKind.CUMULATIVE_TO_INCREMENTAL,
            source_observation_ids=(prev.observation_id, curr.observation_id),
            source_observations=(prev, curr),
            assumptions={
                "rollover_applied": rolled_over,
                "rollover_capacity": str(cap) if cap is not None else None,
            },
        )
        out.append(
            TransformableObservation(
                observation_id=f"{id_prefix}_{idx}",
                value=delta,
                unit=unit,
                currency=curr.currency,
                timestamp=curr.timestamp,
                observation_date=curr.observation_date,
                interval=win,
                is_rate=False,
                is_additive=True,
                origin=ObservationOrigin.CALCULATED,
                status=curr.status,
                provenance=prov,
            )
        )
    return tuple(out)
