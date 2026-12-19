"""Single, multiple, and composite physical sample provenance and weighted aggregation (Section 18.3)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any

from ..enums import ObservationOrigin
from .detection_limits import require_quantified_value
from .enums import SampleKind
from .measurement_basis import ensure_compatible_quality_basis
from .types import QualityObservation, SampleRecord

__all__ = (
    "SampleRecord",
    "create_sample_record",
    "create_composite_sample",
    "compute_composite_measurement",
)


def create_sample_record(
    sample_id: str,
    *,
    sample_location: str,
    sampled_at: datetime,
    sample_kind: SampleKind | str = SampleKind.GRAB,
    **kwargs: Any,
) -> SampleRecord:
    """Create an immutable :class:`SampleRecord` for a physical sample."""
    return SampleRecord(
        sample_id=sample_id,
        sample_kind=sample_kind,
        sample_location=sample_location,
        sampled_at=sampled_at,
        **kwargs,
    )


def create_composite_sample(
    sample_id: str,
    *,
    sample_location: str,
    sampled_at: datetime,
    component_sample_ids: Sequence[str],
    component_weights: Mapping[str, Decimal] | None = None,
    **kwargs: Any,
) -> SampleRecord:
    """Create a composite :class:`SampleRecord` referencing its underlying component samples."""
    kwargs.pop("sample_kind", None)
    return SampleRecord(
        sample_id=sample_id,
        sample_kind=SampleKind.COMPOSITE,
        sample_location=sample_location,
        sampled_at=sampled_at,
        component_sample_ids=tuple(component_sample_ids),
        component_weights=component_weights if component_weights is not None else {},
        **kwargs,
    )


def compute_composite_measurement(
    observations: Sequence[QualityObservation],
    *,
    composite_sample_reference: str,
    weights: Sequence[Decimal] | None = None,
) -> QualityObservation:
    """Compute a weighted-average composite measurement from quantified component samples.

    Refuses combining censored (< LOD / > ULOQ) observations or mismatched units/bases silently.
    """
    items = tuple(observations)
    if not items:
        raise ValueError("observations cannot be empty")
    first = items[0]
    for obs in items:
        ensure_compatible_quality_basis(first, obs)
        if obs.attribute_reference != first.attribute_reference:
            raise ValueError(
                f"Attribute mismatch in composite ({first.attribute_reference!r} vs {obs.attribute_reference!r})"
            )
        if obs.measurement_unit.lower() != first.measurement_unit.lower():
            raise ValueError(
                f"Unit mismatch in composite ({first.measurement_unit!r} vs {obs.measurement_unit!r})"
            )

    vals = [require_quantified_value(o) for o in items]
    if weights is None:
        w_list = [Decimal("1")] * len(items)
    else:
        w_list = list(weights)
        if len(w_list) != len(items):
            raise ValueError("weights length must match observations length")
        if any(isinstance(w, (bool, float)) or not isinstance(w, Decimal) or w <= 0 for w in w_list):
            raise ValueError("weights must all be strictly positive Decimals")

    total_w = sum(w_list, Decimal("0"))
    weighted_avg = sum((v * w for v, w in zip(vals, w_list, strict=True)), Decimal("0")) / total_w
    return QualityObservation(
        attribute_reference=first.attribute_reference,
        measured_value=weighted_avg,
        measurement_unit=first.measurement_unit,
        measurement_basis=first.measurement_basis,
        sample_reference=composite_sample_reference,
        sample_location=first.sample_location,
        sampled_at=max((o.sampled_at for o in items if o.sampled_at is not None), default=None),
        tested_at=max((o.tested_at for o in items if o.tested_at is not None), default=None),
        reported_at=max((o.reported_at for o in items if o.reported_at is not None), default=None),
        laboratory_reference=first.laboratory_reference,
        measurement_method_reference=first.measurement_method_reference,
        status=first.status,
        commodity_sector=first.commodity_sector,
        attribute_category=first.attribute_category,
        origin=ObservationOrigin.CALCULATED,
        metadata={
            "composite_component_count": len(items),
            "component_sample_references": tuple(o.sample_reference for o in items if o.sample_reference),
        },
    )
