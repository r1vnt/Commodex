"""Calculated / formula / netback benchmark assessment constructors (Section 9)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from ....core.conventions.benchmarks.identifiers import BenchmarkId
from ...specifications.identifiers import _text
from .assessment import create_benchmark_assessment
from .enums import AssessmentDiscoveryBasis, BenchmarkAssessmentType
from .types import BenchmarkObservation

__all__ = (
    "CalculatedAssessmentInputs",
    "create_calculated_assessment",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CalculatedAssessmentInputs:
    """Declarative provenance for a formula- or netback-derived benchmark assessment."""

    formula_id: str
    input_benchmark_ids: tuple[BenchmarkId, ...] = ()
    formula_version: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "formula_id", _text(self.formula_id, "formula_id"))
        coerced = tuple(BenchmarkId.coerce(b) for b in self.input_benchmark_ids)
        object.__setattr__(self, "input_benchmark_ids", coerced)
        if self.formula_version is not None:
            object.__setattr__(self, "formula_version", _text(self.formula_version, "formula_version"))
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")


def create_calculated_assessment(
    benchmark_id: BenchmarkId | str,
    *,
    reference_date: date,
    value: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    inputs: CalculatedAssessmentInputs,
    assessment_type: BenchmarkAssessmentType | str = BenchmarkAssessmentType.FORMULA,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> BenchmarkObservation:
    """Create a calculated/formula-derived :class:`BenchmarkObservation` referencing a registered formula ID."""
    if not isinstance(inputs, CalculatedAssessmentInputs):
        raise TypeError("inputs must be a CalculatedAssessmentInputs instance")
    merged_meta = dict(metadata or {})
    merged_meta["formula_id"] = inputs.formula_id
    if inputs.formula_version is not None:
        merged_meta["formula_version"] = inputs.formula_version
    merged_meta["input_benchmark_ids"] = tuple(str(b) for b in inputs.input_benchmark_ids)
    return create_benchmark_assessment(
        benchmark_id,
        reference_date=reference_date,
        value=value,
        currency=currency,
        quotation_unit=quotation_unit,
        assessment_type=assessment_type,
        discovery_basis=AssessmentDiscoveryBasis.CALCULATED,
        metadata=merged_meta,
        **kwargs,
    )
