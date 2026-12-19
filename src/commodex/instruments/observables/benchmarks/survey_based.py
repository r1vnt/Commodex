"""Survey-based / panel-contributed benchmark assessment constructors (Section 9)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from ....core.conventions.benchmarks.identifiers import BenchmarkId
from .assessment import create_benchmark_assessment
from .enums import AssessmentDiscoveryBasis
from .types import BenchmarkObservation

__all__ = (
    "SurveyPanelMetadata",
    "create_survey_based_assessment",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SurveyPanelMetadata:
    """Metadata describing a survey or contributor panel supporting a benchmark assessment."""

    respondent_count: int
    submission_count: int | None = None
    trimmed_outliers: int = 0
    panel_id: str | None = None

    def __post_init__(self) -> None:
        if isinstance(self.respondent_count, bool) or not isinstance(self.respondent_count, int):
            raise TypeError("respondent_count must be an int")
        if self.respondent_count < 0:
            raise ValueError("respondent_count must be non-negative")
        if self.submission_count is not None:
            if isinstance(self.submission_count, bool) or not isinstance(self.submission_count, int):
                raise TypeError("submission_count must be an int or None")
            if self.submission_count < 0:
                raise ValueError("submission_count must be non-negative")
        if isinstance(self.trimmed_outliers, bool) or not isinstance(self.trimmed_outliers, int):
            raise TypeError("trimmed_outliers must be an int")
        if self.trimmed_outliers < 0:
            raise ValueError("trimmed_outliers must be non-negative")


def create_survey_based_assessment(
    benchmark_id: BenchmarkId | str,
    *,
    reference_date: date,
    value: Decimal | int | str,
    currency: str,
    quotation_unit: str,
    panel: SurveyPanelMetadata,
    metadata: dict[str, Any] | None = None,
    **kwargs: Any,
) -> BenchmarkObservation:
    """Create a survey/panel-based :class:`BenchmarkObservation` distinct from executed-transaction assessments."""
    if not isinstance(panel, SurveyPanelMetadata):
        raise TypeError("panel must be a SurveyPanelMetadata instance")
    merged_meta = dict(metadata or {})
    merged_meta["respondent_count"] = panel.respondent_count
    if panel.submission_count is not None:
        merged_meta["submission_count"] = panel.submission_count
    merged_meta["trimmed_outliers"] = panel.trimmed_outliers
    if panel.panel_id is not None:
        merged_meta["panel_id"] = panel.panel_id
    return create_benchmark_assessment(
        benchmark_id,
        reference_date=reference_date,
        value=value,
        currency=currency,
        quotation_unit=quotation_unit,
        discovery_basis=AssessmentDiscoveryBasis.SURVEY_BASED,
        metadata=merged_meta,
        **kwargs,
    )
