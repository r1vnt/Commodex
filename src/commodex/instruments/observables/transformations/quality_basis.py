"""Quality-basis mass conversions (wet <-> dry tonnes) preserving moisture assumptions (Section 32.1)."""

from __future__ import annotations

from decimal import Decimal

from ..enums import ObservationOrigin
from .base import BaseTransformation
from .types import (
    TransformableObservation,
    TransformationKind,
    TransformationProvenance,
    _non_negative_decimal,
)

__all__ = (
    "WetToDryTransformation",
    "DryToWetTransformation",
    "convert_wet_to_dry",
    "convert_dry_to_wet",
)

_ONE = Decimal("1")


def _validate_moisture_fraction(moisture_fraction: Decimal | int | str) -> Decimal:
    m = _non_negative_decimal(moisture_fraction, "moisture_fraction")
    if m >= _ONE:
        raise ValueError(f"moisture_fraction must be strictly less than 1.0 (got {m})")
    return m


def convert_wet_to_dry(
    obs: TransformableObservation,
    *,
    moisture_fraction: Decimal | int | str,
    target_unit: str | None = None,
    assay_reference: str | None = None,
    output_id: str | None = None,
) -> TransformableObservation:
    """Convert wet mass observation to dry mass ``dry = wet * (1 - moisture_fraction)``."""
    if not isinstance(obs, TransformableObservation):
        raise TypeError("obs must be a TransformableObservation")
    m = _validate_moisture_fraction(moisture_fraction)
    dry_val = obs.value * (_ONE - m)
    out_unit = target_unit or obs.unit
    prov = TransformationProvenance(
        transformation_kind=TransformationKind.QUALITY_BASIS,
        source_observation_ids=(obs.observation_id,),
        source_observations=(obs,),
        assumptions={
            "direction": "wet_to_dry",
            "moisture_fraction": str(m),
            "assay_reference": assay_reference,
        },
        core_engine_used="observables.transformations.quality_basis",
        prior_steps=(obs.provenance,) if obs.provenance is not None else (),
    )
    return TransformableObservation(
        observation_id=output_id or f"{obs.observation_id}__dry",
        value=dry_val,
        unit=out_unit,
        currency=obs.currency,
        timestamp=obs.timestamp,
        observation_date=obs.observation_date,
        interval=obs.interval,
        is_rate=obs.is_rate,
        is_additive=obs.is_additive,
        origin=ObservationOrigin.CALCULATED,
        status=obs.status,
        provenance=prov,
        metadata={"moisture_basis": "dry"},
    )


def convert_dry_to_wet(
    obs: TransformableObservation,
    *,
    moisture_fraction: Decimal | int | str,
    target_unit: str | None = None,
    assay_reference: str | None = None,
    output_id: str | None = None,
) -> TransformableObservation:
    """Convert dry mass observation to wet mass ``wet = dry / (1 - moisture_fraction)``."""
    if not isinstance(obs, TransformableObservation):
        raise TypeError("obs must be a TransformableObservation")
    m = _validate_moisture_fraction(moisture_fraction)
    wet_val = obs.value / (_ONE - m)
    out_unit = target_unit or obs.unit
    prov = TransformationProvenance(
        transformation_kind=TransformationKind.QUALITY_BASIS,
        source_observation_ids=(obs.observation_id,),
        source_observations=(obs,),
        assumptions={
            "direction": "dry_to_wet",
            "moisture_fraction": str(m),
            "assay_reference": assay_reference,
        },
        core_engine_used="observables.transformations.quality_basis",
        prior_steps=(obs.provenance,) if obs.provenance is not None else (),
    )
    return TransformableObservation(
        observation_id=output_id or f"{obs.observation_id}__wet",
        value=wet_val,
        unit=out_unit,
        currency=obs.currency,
        timestamp=obs.timestamp,
        observation_date=obs.observation_date,
        interval=obs.interval,
        is_rate=obs.is_rate,
        is_additive=obs.is_additive,
        origin=ObservationOrigin.CALCULATED,
        status=obs.status,
        provenance=prov,
        metadata={"moisture_basis": "wet"},
    )


class WetToDryTransformation(BaseTransformation):
    """Composable unary wet-to-dry quality-basis transformation."""

    def __init__(self, moisture_fraction: Decimal | int | str, *, assay_reference: str | None = None, name: str | None = None) -> None:
        self._m = _validate_moisture_fraction(moisture_fraction)
        self._assay_ref = assay_reference
        self._name = name or f"wet_to_dry:{self._m}"

    @property
    def name(self) -> str:
        return self._name

    @property
    def kind(self) -> TransformationKind:
        return TransformationKind.QUALITY_BASIS

    def apply(self, obs: TransformableObservation, *, output_id: str | None = None) -> TransformableObservation:
        return convert_wet_to_dry(obs, moisture_fraction=self._m, assay_reference=self._assay_ref, output_id=output_id)


class DryToWetTransformation(BaseTransformation):
    """Composable unary dry-to-wet quality-basis transformation."""

    def __init__(self, moisture_fraction: Decimal | int | str, *, assay_reference: str | None = None, name: str | None = None) -> None:
        self._m = _validate_moisture_fraction(moisture_fraction)
        self._assay_ref = assay_reference
        self._name = name or f"dry_to_wet:{self._m}"

    @property
    def name(self) -> str:
        return self._name

    @property
    def kind(self) -> TransformationKind:
        return TransformationKind.QUALITY_BASIS

    def apply(self, obs: TransformableObservation, *, output_id: str | None = None) -> TransformableObservation:
        return convert_dry_to_wet(obs, moisture_fraction=self._m, assay_reference=self._assay_ref, output_id=output_id)
