"""Return transformation (simple, logarithmic, and absolute price changes) with negative-price guards (Section 32.1)."""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum

from ..enums import ObservationOrigin
from .types import (
    TransformableObservation,
    TransformationKind,
    TransformationProvenance,
)

__all__ = (
    "ReturnTransformKind",
    "compute_observation_return",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


class ReturnTransformKind(StrEnum):
    """Supported return transformation formulas."""

    SIMPLE = "simple"
    LOGARITHMIC = "logarithmic"
    ABSOLUTE = "absolute"


def compute_observation_return(
    prior: TransformableObservation,
    current: TransformableObservation,
    *,
    return_kind: ReturnTransformKind | str = ReturnTransformKind.SIMPLE,
    output_id: str | None = None,
) -> TransformableObservation:
    """Compute simple, log, or absolute return from ``prior`` to ``current`` preserving provenance."""
    if not isinstance(prior, TransformableObservation) or not isinstance(current, TransformableObservation):
        raise TypeError("prior and current must be TransformableObservation instances")
    if prior.currency != current.currency:
        raise ValueError(f"Currency mismatch in return transformation: {prior.currency!r} vs {current.currency!r}")
    if prior.unit != current.unit:
        raise ValueError(f"Unit mismatch in return transformation: {prior.unit!r} vs {current.unit!r}")

    kind = return_kind if isinstance(return_kind, ReturnTransformKind) else ReturnTransformKind(str(return_kind).strip().lower())

    if kind is ReturnTransformKind.ABSOLUTE:
        val = current.value - prior.value
        out_unit = current.unit
        out_ccy = current.currency
    elif kind is ReturnTransformKind.SIMPLE:
        if prior.value <= _ZERO:
            raise ValueError(
                f"Simple return requires strictly positive prior price (got {prior.value}); "
                "use ABSOLUTE return for zero or negative commodity prices"
            )
        val = (current.value / prior.value) - _ONE
        out_unit = "return"
        out_ccy = None
    else:
        if prior.value <= _ZERO or current.value <= _ZERO:
            raise ValueError(
                f"Logarithmic return requires strictly positive prices (got prior={prior.value}, current={current.value})"
            )
        val = (current.value / prior.value).ln()
        out_unit = "log_return"
        out_ccy = None

    prov = TransformationProvenance(
        transformation_kind=TransformationKind.RETURN,
        source_observation_ids=(prior.observation_id, current.observation_id),
        source_observations=(prior, current),
        assumptions={"return_kind": kind.value},
        prior_steps=tuple(p for p in (prior.provenance, current.provenance) if p is not None),
    )
    return TransformableObservation(
        observation_id=output_id or f"{current.observation_id}__ret_{kind.value}",
        value=val,
        unit=out_unit,
        currency=out_ccy,
        timestamp=current.timestamp,
        observation_date=current.observation_date,
        is_rate=False,
        is_additive=(kind is ReturnTransformKind.LOGARITHMIC),
        origin=ObservationOrigin.CALCULATED,
        status=current.status,
        provenance=prov,
    )
