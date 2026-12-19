"""Derived observable wrapper bridging observables/transformations into DerivedObservation (Section 33)."""

from __future__ import annotations

from ..transformations.base import BaseTransformation
from ..transformations.types import TransformableObservation
from .types import (
    DerivationProvenance,
    DerivedInputValue,
    DerivedObservableKind,
    DerivedObservation,
)

__all__ = (
    "derive_by_transformation",
)


def derive_by_transformation(
    source: DerivedInputValue,
    transformation: BaseTransformation,
    *,
    derived_id: str,
    observation_id: str,
) -> DerivedObservation:
    """Apply any :class:`BaseTransformation` (or pipeline) to a :class:`DerivedInputValue` with full provenance."""
    if not isinstance(transformation, BaseTransformation):
        raise TypeError("transformation must be a BaseTransformation")

    t_in = TransformableObservation(
        observation_id=source.observation_id or source.observable_id,
        value=source.value,
        unit=source.unit,
        currency=source.currency,
        timestamp=source.timestamp,
        observation_date=source.observation_date,
        status=source.status,
    )
    t_out = transformation.apply(t_in, output_id=observation_id)
    assumptions = dict(t_out.provenance.assumptions) if t_out.provenance is not None else {}
    assumptions["transformation_name"] = transformation.name

    prov = DerivationProvenance(
        derived_id=derived_id,
        kind=DerivedObservableKind.CONVERSION,
        inputs_used={source.observable_id: source},
        parameters_used=assumptions,
        expression_or_formula=f"transformation:{transformation.name}",
        dependency_order=(source.observable_id, derived_id),
    )
    return DerivedObservation(
        observation_id=observation_id,
        derived_id=derived_id,
        value=t_out.value,
        unit=t_out.unit,
        currency=t_out.currency,
        as_of_date=t_out.observation_date,
        timestamp=t_out.timestamp,
        status=t_out.status,
        provenance=prov,
    )
