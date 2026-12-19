"""Composable multi-step transformation pipelines preserving full chained provenance (Section 32)."""

from __future__ import annotations

from collections.abc import Sequence

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin
from .base import BaseTransformation
from .types import (
    TransformableObservation,
    TransformationKind,
    TransformationProvenance,
)

__all__ = (
    "TransformationPipeline",
    "compose_transformations",
)


class TransformationPipeline(BaseTransformation):
    """Ordered sequence of unary :class:`BaseTransformation` steps preserving full lineage back to the original input."""

    def __init__(self, name: str, steps: Sequence[BaseTransformation]) -> None:
        self._name = _text(name, "name")
        step_tuple = tuple(steps)
        if not step_tuple:
            raise ValueError("TransformationPipeline requires at least one step")
        for s in step_tuple:
            if not isinstance(s, BaseTransformation):
                raise TypeError("All pipeline steps must be BaseTransformation instances")
        self._steps = step_tuple

    @property
    def name(self) -> str:
        return self._name

    @property
    def kind(self) -> TransformationKind:
        return TransformationKind.COMPOSITE

    @property
    def steps(self) -> tuple[BaseTransformation, ...]:
        return self._steps

    def apply(self, obs: TransformableObservation, *, output_id: str | None = None) -> TransformableObservation:
        if not isinstance(obs, TransformableObservation):
            raise TypeError("obs must be a TransformableObservation")
        current = obs
        step_provenances: list[TransformationProvenance] = []
        for step in self._steps:
            current = step.apply(current)
            if current.provenance is not None:
                step_provenances.append(current.provenance)

        composite_prov = TransformationProvenance(
            transformation_kind=TransformationKind.COMPOSITE,
            source_observation_ids=(obs.observation_id,),
            source_observations=(obs,),
            assumptions={
                "pipeline_name": self._name,
                "step_names": tuple(s.name for s in self._steps),
                "step_count": len(self._steps),
            },
            prior_steps=tuple(step_provenances),
        )
        return TransformableObservation(
            observation_id=output_id or f"{obs.observation_id}__{self._name}",
            value=current.value,
            unit=current.unit,
            currency=current.currency,
            timestamp=current.timestamp,
            observation_date=current.observation_date,
            interval=current.interval,
            is_rate=current.is_rate,
            is_additive=current.is_additive,
            origin=ObservationOrigin.CALCULATED,
            status=current.status,
            provenance=composite_prov,
            metadata=current.metadata,
        )


def compose_transformations(name: str, steps: Sequence[BaseTransformation]) -> TransformationPipeline:
    """Create a composable :class:`TransformationPipeline` from ordered steps."""
    return TransformationPipeline(name=name, steps=steps)
