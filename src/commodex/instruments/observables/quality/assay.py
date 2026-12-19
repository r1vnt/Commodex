"""Preliminary, final, and umpire assay constructors and assay split-comparison helpers (Section 18.3)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from .detection_limits import require_quantified_value
from .enums import AssayStage
from .measurement_basis import ensure_compatible_quality_basis
from .types import AssayRecord, QualityObservation

__all__ = (
    "AssayRecord",
    "create_preliminary_assay",
    "create_final_assay",
    "create_umpire_assay",
    "get_assay_attribute",
    "compare_assay_attributes",
)


def create_preliminary_assay(
    assay_id: str,
    *,
    observations: Sequence[QualityObservation],
    **kwargs: Any,
) -> AssayRecord:
    """Create a provisional/preliminary :class:`AssayRecord`."""
    kwargs.pop("assay_stage", None)
    return AssayRecord(
        assay_id=assay_id,
        assay_stage=AssayStage.PROVISIONAL,
        observations=tuple(observations),
        **kwargs,
    )


def create_final_assay(
    assay_id: str,
    *,
    observations: Sequence[QualityObservation],
    **kwargs: Any,
) -> AssayRecord:
    """Create a binding final :class:`AssayRecord`."""
    kwargs.pop("assay_stage", None)
    return AssayRecord(
        assay_id=assay_id,
        assay_stage=AssayStage.FINAL,
        observations=tuple(observations),
        **kwargs,
    )


def create_umpire_assay(
    assay_id: str,
    *,
    observations: Sequence[QualityObservation],
    **kwargs: Any,
) -> AssayRecord:
    """Create an independent umpire :class:`AssayRecord` resolving a buyer/seller assay dispute."""
    kwargs.pop("assay_stage", None)
    return AssayRecord(
        assay_id=assay_id,
        assay_stage=AssayStage.UMPIRE,
        observations=tuple(observations),
        **kwargs,
    )


def get_assay_attribute(assay: AssayRecord, attribute_reference: str) -> QualityObservation | None:
    """Lookup a single :class:`QualityObservation` by ``attribute_reference`` within an assay."""
    if not isinstance(assay, AssayRecord):
        raise TypeError("assay must be an AssayRecord")
    target = attribute_reference.strip().lower()
    for obs in assay.observations:
        if obs.attribute_reference.lower() == target:
            return obs
    return None


def compare_assay_attributes(
    first: AssayRecord,
    second: AssayRecord,
    *,
    attribute_reference: str,
) -> Decimal:
    """Return exact difference ``first - second`` for ``attribute_reference`` verifying compatible unit and basis."""
    obs1 = get_assay_attribute(first, attribute_reference)
    obs2 = get_assay_attribute(second, attribute_reference)
    if obs1 is None or obs2 is None:
        raise ValueError(f"Attribute {attribute_reference!r} must exist in both assays")
    ensure_compatible_quality_basis(obs1, obs2)
    if obs1.measurement_unit.lower() != obs2.measurement_unit.lower():
        raise ValueError(f"Unit mismatch ({obs1.measurement_unit} vs {obs2.measurement_unit})")
    return require_quantified_value(obs1) - require_quantified_value(obs2)
