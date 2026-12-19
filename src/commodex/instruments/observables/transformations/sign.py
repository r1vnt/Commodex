"""Sign, negation, and absolute-value transformations (Section 32)."""

from __future__ import annotations

from decimal import Decimal

from ..enums import ObservationOrigin
from .base import BaseTransformation
from .types import (
    TransformableObservation,
    TransformationKind,
    TransformationProvenance,
)

__all__ = (
    "SignTransformation",
    "negate_observation",
    "apply_sign",
    "absolute_observation",
)


def apply_sign(
    obs: TransformableObservation,
    *,
    sign: int,
    reason: str = "directional_sign",
    output_id: str | None = None,
) -> TransformableObservation:
    """Apply an explicit sign (+1 or -1) to an observation with full provenance."""
    if not isinstance(obs, TransformableObservation):
        raise TypeError("obs must be a TransformableObservation")
    if sign not in (-1, 1):
        raise ValueError(f"sign must be +1 or -1 (got {sign!r})")
    prov = TransformationProvenance(
        transformation_kind=TransformationKind.SIGN,
        source_observation_ids=(obs.observation_id,),
        source_observations=(obs,),
        assumptions={"sign": sign, "reason": reason},
        prior_steps=(obs.provenance,) if obs.provenance is not None else (),
    )
    return TransformableObservation(
        observation_id=output_id or f"{obs.observation_id}__sign_{'pos' if sign > 0 else 'neg'}",
        value=obs.value * Decimal(sign),
        unit=obs.unit,
        currency=obs.currency,
        timestamp=obs.timestamp,
        observation_date=obs.observation_date,
        interval=obs.interval,
        is_rate=obs.is_rate,
        is_additive=obs.is_additive,
        origin=ObservationOrigin.CALCULATED,
        status=obs.status,
        provenance=prov,
    )


def negate_observation(
    obs: TransformableObservation,
    *,
    reason: str = "negation",
    output_id: str | None = None,
) -> TransformableObservation:
    """Negate an observation's value (multiply by -1)."""
    return apply_sign(obs, sign=-1, reason=reason, output_id=output_id)


def absolute_observation(
    obs: TransformableObservation,
    *,
    output_id: str | None = None,
) -> TransformableObservation:
    """Take exact absolute value of an observation."""
    if not isinstance(obs, TransformableObservation):
        raise TypeError("obs must be a TransformableObservation")
    prov = TransformationProvenance(
        transformation_kind=TransformationKind.SIGN,
        source_observation_ids=(obs.observation_id,),
        source_observations=(obs,),
        assumptions={"operation": "abs"},
        prior_steps=(obs.provenance,) if obs.provenance is not None else (),
    )
    return TransformableObservation(
        observation_id=output_id or f"{obs.observation_id}__abs",
        value=abs(obs.value),
        unit=obs.unit,
        currency=obs.currency,
        timestamp=obs.timestamp,
        observation_date=obs.observation_date,
        interval=obs.interval,
        is_rate=obs.is_rate,
        is_additive=obs.is_additive,
        origin=ObservationOrigin.CALCULATED,
        status=obs.status,
        provenance=prov,
    )


class SignTransformation(BaseTransformation):
    """Composable unary sign transformation."""

    def __init__(self, sign: int = -1, *, reason: str = "directional_sign", name: str | None = None) -> None:
        if sign not in (-1, 1):
            raise ValueError("sign must be +1 or -1")
        self._sign = sign
        self._reason = reason
        self._name = name or f"sign:{sign:+d}"

    @property
    def name(self) -> str:
        return self._name

    @property
    def kind(self) -> TransformationKind:
        return TransformationKind.SIGN

    def apply(self, obs: TransformableObservation, *, output_id: str | None = None) -> TransformableObservation:
        return apply_sign(obs, sign=self._sign, reason=self._reason, output_id=output_id)
