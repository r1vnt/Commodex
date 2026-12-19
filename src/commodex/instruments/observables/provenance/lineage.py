"""Complete derived-observation lineage reconstruction (Section 40.2).

Enables full reconstruction of:
- Which observations were selected
- Which revisions were selected
- Which observations were excluded (with explicit reasons)
- Which units and currencies were used
- Which weighting convention was applied
- Which missing-data policy was used
- Which knowledge-time cutoff was enforced
- Which implementation version produced the result
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from .transformation_history import TransformationHistory
from .types import (
    _exact_decimal_opt,
    _freeze_meta,
    _normalize_currency,
    _opt_text,
    _opt_utc,
    _stable_fingerprint,
)

__all__ = (
    "LineageInputRef",
    "ExcludedObservationRef",
    "ObservationLineage",
    "reconstruct_lineage_summary",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class LineageInputRef:
    """Single selected input observation participating in a derived or aggregated observation."""

    observation_id: str
    observable_reference: str
    revision_number: int = 0
    unit: str | None = None
    currency: str | None = None
    weight: Decimal | None = None
    knowledge_time: datetime | None = None
    source_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        if isinstance(self.revision_number, bool) or not isinstance(self.revision_number, int) or self.revision_number < 0:
            raise ValueError("revision_number must be a non-negative integer")
        object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        object.__setattr__(self, "weight", _exact_decimal_opt(self.weight, "weight"))
        object.__setattr__(self, "knowledge_time", _opt_utc(self.knowledge_time, "knowledge_time"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ExcludedObservationRef:
    """Audit record of a candidate observation excluded during selection or aggregation."""

    observation_id: str
    observable_reference: str
    revision_number: int = 0
    exclusion_reason: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        object.__setattr__(self, "observable_reference", _text(self.observable_reference, "observable_reference"))
        if isinstance(self.revision_number, bool) or not isinstance(self.revision_number, int) or self.revision_number < 0:
            raise ValueError("revision_number must be a non-negative integer")
        object.__setattr__(self, "exclusion_reason", _text(self.exclusion_reason, "exclusion_reason"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationLineage:
    """Complete immutable lineage graph capturing all eight Section 40.2 reconstruction requirements."""

    lineage_id: str
    target_observation_id: str
    selected_inputs: tuple[LineageInputRef, ...]
    excluded_inputs: tuple[ExcludedObservationRef, ...] = ()
    revision_policy: str | None = None
    weighting_convention: str | None = None
    missing_data_policy: str | None = None
    knowledge_time_cutoff: datetime | None = None
    output_unit: str | None = None
    output_currency: str | None = None
    implementation_version: str
    transformation_history: TransformationHistory = field(default_factory=TransformationHistory)
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    lineage_fingerprint: str = ""

    def __post_init__(self) -> None:
        lid = _text(self.lineage_id, "lineage_id")
        tid = _text(self.target_observation_id, "target_observation_id")
        sel = tuple(self.selected_inputs)
        exc = tuple(self.excluded_inputs)
        for s in sel:
            if not isinstance(s, LineageInputRef):
                raise TypeError("All selected_inputs must be LineageInputRef instances")
        for e in exc:
            if not isinstance(e, ExcludedObservationRef):
                raise TypeError("All excluded_inputs must be ExcludedObservationRef instances")
        rpol = _opt_text(self.revision_policy, "revision_policy")
        wconv = _opt_text(self.weighting_convention, "weighting_convention")
        mpol = _opt_text(self.missing_data_policy, "missing_data_policy")
        cutoff = _opt_utc(self.knowledge_time_cutoff, "knowledge_time_cutoff")
        ounit = _opt_text(self.output_unit, "output_unit")
        occy = _normalize_currency(self.output_currency, "output_currency")
        impl = _text(self.implementation_version, "implementation_version")
        if not isinstance(self.transformation_history, TransformationHistory):
            raise TypeError("transformation_history must be a TransformationHistory")
        meta = _freeze_meta(self.metadata)

        object.__setattr__(self, "lineage_id", lid)
        object.__setattr__(self, "target_observation_id", tid)
        object.__setattr__(self, "selected_inputs", sel)
        object.__setattr__(self, "excluded_inputs", exc)
        object.__setattr__(self, "revision_policy", rpol)
        object.__setattr__(self, "weighting_convention", wconv)
        object.__setattr__(self, "missing_data_policy", mpol)
        object.__setattr__(self, "knowledge_time_cutoff", cutoff)
        object.__setattr__(self, "output_unit", ounit)
        object.__setattr__(self, "output_currency", occy)
        object.__setattr__(self, "implementation_version", impl)
        object.__setattr__(self, "metadata", meta)

        fp = _stable_fingerprint(
            {
                "target_observation_id": tid,
                "selected_inputs": [
                    {
                        "id": x.observation_id,
                        "obs": x.observable_reference,
                        "rev": x.revision_number,
                        "unit": x.unit,
                        "currency": x.currency,
                        "weight": str(x.weight) if x.weight is not None else None,
                    }
                    for x in sel
                ],
                "excluded_inputs": [
                    {"id": x.observation_id, "rev": x.revision_number, "reason": x.exclusion_reason}
                    for x in exc
                ],
                "revision_policy": rpol,
                "weighting_convention": wconv,
                "missing_data_policy": mpol,
                "knowledge_time_cutoff": cutoff.isoformat() if cutoff is not None else None,
                "output_unit": ounit,
                "output_currency": occy,
                "implementation_version": impl,
                "transformations": self.transformation_history.fingerprint,
            }
        )
        object.__setattr__(self, "lineage_fingerprint", fp)

    @property
    def selected_observation_ids(self) -> tuple[str, ...]:
        return tuple(x.observation_id for x in self.selected_inputs)

    @property
    def selected_revisions(self) -> dict[str, int]:
        return {x.observation_id: x.revision_number for x in self.selected_inputs}

    @property
    def excluded_observation_ids(self) -> tuple[str, ...]:
        return tuple(x.observation_id for x in self.excluded_inputs)

    @property
    def input_units(self) -> tuple[str, ...]:
        return tuple(sorted({x.unit for x in self.selected_inputs if x.unit is not None}))

    @property
    def input_currencies(self) -> tuple[str, ...]:
        return tuple(sorted({x.currency for x in self.selected_inputs if x.currency is not None}))


def reconstruct_lineage_summary(lineage: ObservationLineage) -> dict[str, Any]:
    """Return a structured reconstruction dictionary covering all eight Section 40.2 items."""
    if not isinstance(lineage, ObservationLineage):
        raise TypeError("lineage must be an ObservationLineage")
    return {
        "target_observation_id": lineage.target_observation_id,
        "selected_observations": lineage.selected_observation_ids,
        "selected_revisions": lineage.selected_revisions,
        "excluded_observations": [
            {
                "observation_id": e.observation_id,
                "revision_number": e.revision_number,
                "reason": e.exclusion_reason,
            }
            for e in lineage.excluded_inputs
        ],
        "input_units": lineage.input_units,
        "input_currencies": lineage.input_currencies,
        "output_unit": lineage.output_unit,
        "output_currency": lineage.output_currency,
        "revision_policy": lineage.revision_policy,
        "weighting_convention": lineage.weighting_convention,
        "missing_data_policy": lineage.missing_data_policy,
        "knowledge_time_cutoff": (
            lineage.knowledge_time_cutoff.isoformat() if lineage.knowledge_time_cutoff is not None else None
        ),
        "implementation_version": lineage.implementation_version,
        "transformations": lineage.transformation_history.transformation_references,
        "lineage_fingerprint": lineage.lineage_fingerprint,
    }
