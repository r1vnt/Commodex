"""Index rebasing transformation preserving anchor level and scaling provenance (Section 32.1)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from ..enums import ObservationOrigin
from .types import (
    TransformableObservation,
    TransformationKind,
    TransformationProvenance,
    _positive_decimal,
)

__all__ = (
    "rebase_observation_series",
)


def rebase_observation_series(
    observations: Sequence[TransformableObservation],
    *,
    anchor_observation_id: str | None = None,
    new_base_level: Decimal | int | str = Decimal("100"),
    id_prefix: str = "REBASED",
) -> tuple[TransformableObservation, ...]:
    """Rebase a series of index/price observations so the anchor observation equals ``new_base_level``."""
    seq = tuple(observations)
    if not seq:
        raise ValueError("observations cannot be empty")
    target_base = _positive_decimal(new_base_level, "new_base_level")

    if anchor_observation_id is None:
        anchor = seq[0]
    else:
        matches = [o for o in seq if o.observation_id == anchor_observation_id]
        if not matches:
            raise KeyError(f"Anchor observation {anchor_observation_id!r} not found in series")
        anchor = matches[0]

    if anchor.value <= Decimal("0"):
        raise ValueError(f"Anchor observation {anchor.observation_id!r} must be strictly positive (got {anchor.value})")

    scale = target_base / anchor.value
    out: list[TransformableObservation] = []
    for obs in seq:
        prov = TransformationProvenance(
            transformation_kind=TransformationKind.REBASING,
            source_observation_ids=(obs.observation_id, anchor.observation_id),
            source_observations=(obs, anchor),
            assumptions={
                "anchor_observation_id": anchor.observation_id,
                "anchor_original_value": str(anchor.value),
                "new_base_level": str(target_base),
                "scale_factor": str(scale),
            },
            prior_steps=(obs.provenance,) if obs.provenance is not None else (),
        )
        out.append(
            TransformableObservation(
                observation_id=f"{id_prefix}_{obs.observation_id}",
                value=obs.value * scale,
                unit="index",
                currency=None,
                timestamp=obs.timestamp,
                observation_date=obs.observation_date,
                interval=obs.interval,
                is_rate=False,
                is_additive=False,
                origin=ObservationOrigin.CALCULATED,
                status=obs.status,
                provenance=prov,
            )
        )
    return tuple(out)
