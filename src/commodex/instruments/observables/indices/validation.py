"""Validation for index definitions, observations, constituent schedules, and Section 10.2 provenance rules."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .types import (
    IndexConstituentSchedule,
    IndexDefinition,
    IndexObservation,
    IndexOriginKind,
)

__all__ = (
    "IndexValidationIssue",
    "IndexValidationResult",
    "validate_index_definition",
    "validate_index_observation",
    "validate_constituent_schedule",
)

_ONE = Decimal("1")
_WEIGHT_TOL = Decimal("0.0001")


@dataclass(frozen=True, slots=True, kw_only=True)
class IndexValidationIssue:
    """Structured diagnostic emitted during index validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class IndexValidationResult:
    """Immutable validation report for index definitions, observations, and schedules."""

    is_valid: bool
    issues: tuple[IndexValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_index_definition(
    definition: IndexDefinition,
    *,
    require_base_specification: bool = False,
) -> IndexValidationResult:
    """Validate structural consistency of an :class:`IndexDefinition`."""
    if not isinstance(definition, IndexDefinition):
        raise TypeError("definition must be an IndexDefinition")
    issues: list[IndexValidationIssue] = []

    if require_base_specification:
        if definition.base_period is None:
            issues.append(
                IndexValidationIssue(
                    code="MISSING_BASE_PERIOD",
                    message=f"Index {definition.index_id!r} requires base_period",
                    field_path="base_period",
                )
            )
        if definition.base_value is None:
            issues.append(
                IndexValidationIssue(
                    code="MISSING_BASE_VALUE",
                    message=f"Index {definition.index_id!r} requires base_value",
                    field_path="base_value",
                )
            )

    if definition.methodology is not None and definition.methodology.version != definition.methodology_version:
        issues.append(
            IndexValidationIssue(
                code="METHODOLOGY_VERSION_MISMATCH",
                message=(
                    f"Definition methodology_version ({definition.methodology_version!r}) != "
                    f"methodology.version ({definition.methodology.version!r})"
                ),
                field_path="methodology_version",
            )
        )

    return IndexValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_index_observation(
    observation: IndexObservation,
    *,
    definition: IndexDefinition | None = None,
    require_provider_observed: bool = False,
    require_base_metadata: bool = False,
    require_publication_timestamp: bool = False,
) -> IndexValidationResult:
    """Validate an :class:`IndexObservation` and enforce Section 10.2 origin & consistency rules."""
    if not isinstance(observation, IndexObservation):
        raise TypeError("observation must be an IndexObservation")
    issues: list[IndexValidationIssue] = []

    if require_provider_observed and not observation.is_provider_observed:
        issues.append(
            IndexValidationIssue(
                code="NON_PROVIDER_OBSERVED_INDEX",
                message=(
                    f"Index observation {observation.index_id!r} has origin_kind="
                    f"{observation.origin_kind.value!r}; an externally observed provider level is required"
                ),
                field_path="origin_kind",
            )
        )

    if observation.origin_kind is IndexOriginKind.PROVIDER_OBSERVED and observation.provider_id is None:
        issues.append(
            IndexValidationIssue(
                code="PROVIDER_OBSERVED_MISSING_PROVIDER_ID",
                message="Provider-observed index level should record provider_id",
                severity="warning",
                field_path="provider_id",
            )
        )

    if require_base_metadata:
        if observation.base_period is None:
            issues.append(
                IndexValidationIssue(
                    code="MISSING_BASE_PERIOD",
                    message=f"Index observation {observation.index_id!r} is missing base_period",
                    field_path="base_period",
                )
            )
        if observation.base_value is None:
            issues.append(
                IndexValidationIssue(
                    code="MISSING_BASE_VALUE",
                    message=f"Index observation {observation.index_id!r} is missing base_value",
                    field_path="base_value",
                )
            )

    if require_publication_timestamp and observation.published_at is None:
        issues.append(
            IndexValidationIssue(
                code="MISSING_PUBLICATION_TIMESTAMP",
                message=f"Index observation {observation.index_id!r} requires published_at timestamp",
                field_path="published_at",
            )
        )

    if definition is not None:
        if not isinstance(definition, IndexDefinition):
            raise TypeError("definition must be an IndexDefinition or None")
        if observation.index_id != definition.index_id:
            issues.append(
                IndexValidationIssue(
                    code="INDEX_ID_MISMATCH",
                    message=f"Observation index_id ({observation.index_id!r}) != definition ({definition.index_id!r})",
                    field_path="index_id",
                )
            )
        if observation.methodology_version != definition.methodology_version:
            issues.append(
                IndexValidationIssue(
                    code="METHODOLOGY_VERSION_MISMATCH",
                    message=(
                        f"Observation methodology_version ({observation.methodology_version!r}) != "
                        f"definition ({definition.methodology_version!r})"
                    ),
                    field_path="methodology_version",
                )
            )
        if definition.base_period is not None and observation.base_period is not None:
            if observation.base_period != definition.base_period:
                issues.append(
                    IndexValidationIssue(
                        code="BASE_PERIOD_MISMATCH",
                        message=(
                            f"Observation base_period ({observation.base_period!r}) != "
                            f"definition ({definition.base_period!r})"
                        ),
                        field_path="base_period",
                    )
                )
        if definition.currency is not None and observation.currency != definition.currency:
            issues.append(
                IndexValidationIssue(
                    code="CURRENCY_MISMATCH",
                    message=f"Observation currency ({observation.currency!r}) != definition ({definition.currency!r})",
                    field_path="currency",
                )
            )
        if not definition.is_effective_on(observation.reference_date):
            issues.append(
                IndexValidationIssue(
                    code="OBSERVATION_OUTSIDE_EFFECTIVE_PERIOD",
                    message=(
                        f"Reference date {observation.reference_date} is outside index "
                        f"{definition.index_id!r} effective period"
                    ),
                    field_path="reference_date",
                )
            )

    return IndexValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_constituent_schedule(
    schedule: IndexConstituentSchedule,
    *,
    require_unit_weight_sum: bool = True,
    allow_negative_weights: bool = False,
) -> IndexValidationResult:
    """Validate weights and membership of an :class:`IndexConstituentSchedule`."""
    if not isinstance(schedule, IndexConstituentSchedule):
        raise TypeError("schedule must be an IndexConstituentSchedule")
    issues: list[IndexValidationIssue] = []

    if not allow_negative_weights:
        for c in schedule.constituents:
            if c.weight < 0:
                issues.append(
                    IndexValidationIssue(
                        code="NEGATIVE_CONSTITUENT_WEIGHT",
                        message=f"Constituent {c.constituent_id!r} has negative weight {c.weight}",
                        field_path=f"constituents.{c.constituent_id}.weight",
                    )
                )

    if require_unit_weight_sum and abs(schedule.total_weight - _ONE) > _WEIGHT_TOL:
        issues.append(
            IndexValidationIssue(
                code="WEIGHT_SUM_NOT_UNITY",
                message=f"Constituent weights sum to {schedule.total_weight}, expected 1.0",
                field_path="constituents",
            )
        )

    return IndexValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
