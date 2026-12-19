"""Validation for sampled observations, lineage completeness, and official-label integrity (Section 29.2)."""

from __future__ import annotations

from dataclasses import dataclass

from .ohlc import SampledOHLC
from .types import SampledObservation

__all__ = (
    "SamplingValidationIssue",
    "SamplingValidationResult",
    "validate_sampled_observation",
    "validate_official_exchange_close_claim",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SamplingValidationIssue:
    """Structured diagnostic emitted during sampling validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class SamplingValidationResult:
    """Immutable validation report for sampled observations."""

    is_valid: bool
    issues: tuple[SamplingValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_sampled_observation(
    obs: SampledObservation | SampledOHLC,
    *,
    require_non_empty: bool = False,
    reject_partial_window: bool = False,
) -> SamplingValidationResult:
    """Validate sample counts, lineage completeness, and partial/empty window policies."""
    if not isinstance(obs, (SampledObservation, SampledOHLC)):
        raise TypeError("obs must be a SampledObservation or SampledOHLC")
    issues: list[SamplingValidationIssue] = []

    if require_non_empty and obs.is_empty:
        issues.append(
            SamplingValidationIssue(
                code="EMPTY_SAMPLING_WINDOW",
                message=f"Sampled observation {obs.sample_id!r} is empty (sample_count={obs.lineage.sample_count})",
                field_path="is_empty",
            )
        )
    if not obs.is_empty and obs.lineage.sample_count < obs.lineage.min_sample_count:
        issues.append(
            SamplingValidationIssue(
                code="BELOW_MINIMUM_SAMPLE_COUNT",
                message=(
                    f"sample_count ({obs.lineage.sample_count}) is below "
                    f"min_sample_count ({obs.lineage.min_sample_count})"
                ),
                field_path="lineage.sample_count",
            )
        )
    if reject_partial_window and obs.lineage.is_partial_window:
        issues.append(
            SamplingValidationIssue(
                code="PARTIAL_SAMPLING_WINDOW",
                message=f"Sampled observation {obs.sample_id!r} was constructed over a partial window",
                field_path="lineage.is_partial_window",
            )
        )

    return SamplingValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_official_exchange_close_claim(
    obs: SampledObservation | SampledOHLC,
) -> SamplingValidationResult:
    """Ensure a sampled close constructed from intraday samples is NOT treated as an official exchange close
    unless backed by an explicit ``official_definition_reference``.
    """
    if not isinstance(obs, (SampledObservation, SampledOHLC)):
        raise TypeError("obs must be a SampledObservation or SampledOHLC")
    issues: list[SamplingValidationIssue] = []

    if obs.lineage.is_constructed_from_samples and not obs.lineage.is_official_exchange_price:
        issues.append(
            SamplingValidationIssue(
                code="UNOFFICIAL_CONSTRUCTED_CLOSE",
                message=(
                    f"Sampled observation {obs.sample_id!r} was constructed via {obs.lineage.sampling_method.value!r} "
                    "without an official_definition_reference and must NOT be labelled an official exchange closing price"
                ),
                field_path="lineage.official_definition_reference",
            )
        )

    return SamplingValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
