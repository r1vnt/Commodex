"""Explicit path observation requirements and completeness checks (Section 31.1)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from .base import PathExtractionResult, extract_numeric_path

__all__ = (
    "PathCompletenessPolicy",
    "PathObservationRequirement",
    "PathRequirementCheck",
    "check_path_requirements",
)


class PathCompletenessPolicy(StrEnum):
    """Policy governing whether a partial observation history can be evaluated."""

    STRICT_COMPLETE = "strict_complete"
    ALLOW_PARTIAL = "allow_partial"
    MINIMUM_OBSERVATIONS = "minimum_observations"


@dataclass(frozen=True, slots=True, kw_only=True)
class PathObservationRequirement:
    """Declares required path observable, expected length/window, and completeness policy."""

    requirement_id: str
    path_key: str
    expected_length: int | None = None
    minimum_observations: int = 1
    completeness_policy: PathCompletenessPolicy = PathCompletenessPolicy.STRICT_COMPLETE
    schedule_reference: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "requirement_id", _text(self.requirement_id, "requirement_id"))
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        if self.expected_length is not None and (
            isinstance(self.expected_length, bool) or not isinstance(self.expected_length, int) or self.expected_length <= 0
        ):
            raise ValueError("expected_length must be a positive int or None")
        if isinstance(self.minimum_observations, bool) or not isinstance(self.minimum_observations, int) or self.minimum_observations < 1:
            raise ValueError("minimum_observations must be an int >= 1")
        pol = (
            self.completeness_policy
            if isinstance(self.completeness_policy, PathCompletenessPolicy)
            else PathCompletenessPolicy(str(self.completeness_policy))
        )
        object.__setattr__(self, "completeness_policy", pol)
        if self.schedule_reference is not None:
            object.__setattr__(self, "schedule_reference", _text(self.schedule_reference, "schedule_reference"))


@dataclass(frozen=True, slots=True, kw_only=True)
class PathRequirementCheck:
    """Result of checking a :class:`PathObservationRequirement` against a context."""

    requirement_id: str
    path_key: str
    extracted: PathExtractionResult
    is_satisfied: bool
    remaining_observations: int | None = None
    detail: str = ""


def check_path_requirements(
    requirement: PathObservationRequirement,
    context: Any,
) -> PathRequirementCheck:
    """Verify whether ``context`` satisfies a :class:`PathObservationRequirement`."""
    ext = extract_numeric_path(context, requirement.path_key, expected_length=requirement.expected_length)
    obs_count = len(ext.values)
    remaining = (
        max(0, requirement.expected_length - obs_count) if requirement.expected_length is not None else None
    )

    if obs_count == 0:
        return PathRequirementCheck(
            requirement_id=requirement.requirement_id,
            path_key=requirement.path_key,
            extracted=ext,
            is_satisfied=False,
            remaining_observations=remaining,
            detail="no_observations_available",
        )

    if requirement.completeness_policy is PathCompletenessPolicy.STRICT_COMPLETE:
        ok = ext.is_complete and obs_count >= requirement.minimum_observations
    elif requirement.completeness_policy is PathCompletenessPolicy.MINIMUM_OBSERVATIONS:
        ok = obs_count >= requirement.minimum_observations
    else:
        ok = obs_count >= 1

    return PathRequirementCheck(
        requirement_id=requirement.requirement_id,
        path_key=requirement.path_key,
        extracted=ext,
        is_satisfied=ok,
        remaining_observations=remaining,
        detail="satisfied" if ok else f"insufficient_observations({obs_count})",
    )
