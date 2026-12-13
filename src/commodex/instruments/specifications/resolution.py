"""Precedence-governed specification resolution with conflict rejection (Section 19.2).

Recommended 8-level precedence hierarchy (highest to lowest):
1. Mandatory applicable contractual or venue constraints.
2. Explicit permitted contract-specific overrides.
3. Individual instrument specification.
4. Contract-series specification.
5. Product specification.
6. Instrument and commodity profile.
7. Market convention references.
8. Explicitly permitted generic defaults.

Equal-precedence conflicts are rejected explicitly rather than hidden through
arbitrary tie-breaking.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from .base import ProductSpecification
from .exceptions import ConflictingSpecificationError, SpecificationResolutionError
from .identifiers import _text
from .overrides import (
    EffectiveSpecificationOverride,
    OverridePolicyConfig,
    apply_specification_overrides,
)
from .registry import SpecificationRegistry
from .serialisation import fingerprint as compute_spec_fingerprint
from .types import SpecificationContext

__all__ = [
    "DEFAULT_RESOLUTION_PRECEDENCE",
    "MandatoryConstraint",
    "MandatoryConstraintViolationError",
    "ResolvedSpecificationResult",
    "SpecificationCandidate",
    "SpecificationConflictError",
    "SpecificationResolutionLevel",
    "resolve_specification",
]


class SpecificationResolutionLevel(StrEnum):
    """8-level specification resolution precedence hierarchy (Section 19.2)."""

    MANDATORY_CONSTRAINT = "mandatory_constraint"
    CONTRACT_OVERRIDE = "contract_override"
    INSTRUMENT = "instrument"
    CONTRACT_SERIES = "contract_series"
    PRODUCT = "product"
    PROFILE = "profile"
    MARKET_CONVENTION = "market_convention"
    GENERIC_DEFAULT = "generic_default"


DEFAULT_RESOLUTION_PRECEDENCE: tuple[SpecificationResolutionLevel, ...] = (
    SpecificationResolutionLevel.MANDATORY_CONSTRAINT,
    SpecificationResolutionLevel.CONTRACT_OVERRIDE,
    SpecificationResolutionLevel.INSTRUMENT,
    SpecificationResolutionLevel.CONTRACT_SERIES,
    SpecificationResolutionLevel.PRODUCT,
    SpecificationResolutionLevel.PROFILE,
    SpecificationResolutionLevel.MARKET_CONVENTION,
    SpecificationResolutionLevel.GENERIC_DEFAULT,
)

_LEVEL_RANK: dict[SpecificationResolutionLevel, int] = {
    level: idx for idx, level in enumerate(DEFAULT_RESOLUTION_PRECEDENCE)
}


class SpecificationConflictError(ConflictingSpecificationError, ValueError):
    """Raised when two or more equally ranked specification candidates conflict."""

    def __init__(self, message: str, candidates: tuple[SpecificationCandidate, ...] = ()) -> None:
        self.candidates = candidates
        super().__init__(message)


class MandatoryConstraintViolationError(SpecificationResolutionError, ValueError):
    """Raised when a specification or override violates a mandatory contractual or venue constraint."""


@dataclass(frozen=True, slots=True)
class MandatoryConstraint:
    """Mandatory venue or contractual invariant enforced at precedence level 1."""

    constraint_id: str
    field_path: tuple[str, ...]
    expected_value: object
    reason: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "constraint_id", _text(self.constraint_id, "constraint_id"))
        if isinstance(self.field_path, str):
            path = tuple(_text(p, "field_path[]") for p in self.field_path.split("."))
        else:
            path = tuple(_text(p, "field_path[]") for p in self.field_path)
        if not path:
            raise ValueError("field_path cannot be empty")
        object.__setattr__(self, "field_path", path)
        if not isinstance(self.reason, str):
            raise TypeError("reason must be a string")


@dataclass(frozen=True, slots=True)
class SpecificationCandidate:
    """Candidate specification tagged with its resolution precedence level and source."""

    specification: ProductSpecification
    level: SpecificationResolutionLevel = SpecificationResolutionLevel.PRODUCT
    source_id: str | None = None
    mandatory: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.specification, ProductSpecification):
            raise TypeError("specification must be a ProductSpecification")
        object.__setattr__(self, "level", SpecificationResolutionLevel(self.level))
        if self.source_id is not None:
            object.__setattr__(self, "source_id", _text(self.source_id, "source_id"))
        if type(self.mandatory) is not bool:
            raise TypeError("mandatory must be bool")


@dataclass(frozen=True, slots=True)
class ResolvedSpecificationResult:
    """Immutable, traceable resolution output with applied overrides and fingerprint."""

    specification: ProductSpecification
    matched_level: SpecificationResolutionLevel
    source_id: str | None
    applied_overrides: tuple[EffectiveSpecificationOverride, ...]
    resolution_path: tuple[str, ...]
    warnings: tuple[str, ...]
    fingerprint: str
    effective_date: date | None = None
    as_of: datetime | None = None


def _read_path(spec: ProductSpecification, path: tuple[str, ...]) -> object:
    current: Any = spec
    for key in path:
        if isinstance(current, Mapping):
            if key not in current:
                return None
            current = current[key]
        else:
            if not hasattr(current, key):
                return None
            current = getattr(current, key)
    return current


def _infer_level_from_spec(spec: ProductSpecification) -> SpecificationResolutionLevel:
    raw = spec.parameters.get("resolution_level")
    if isinstance(raw, SpecificationResolutionLevel):
        return raw
    if isinstance(raw, str):
        try:
            return SpecificationResolutionLevel(raw.strip().lower())
        except ValueError:
            pass
    if spec.parameters.get("is_generic_default") is True:
        return SpecificationResolutionLevel.GENERIC_DEFAULT
    if spec.parameters.get("instrument_id") is not None:
        return SpecificationResolutionLevel.INSTRUMENT
    if spec.parameters.get("series_id") is not None:
        return SpecificationResolutionLevel.CONTRACT_SERIES
    return SpecificationResolutionLevel.PRODUCT


def _matches_context(spec: ProductSpecification, context: SpecificationContext) -> bool:
    if not spec.applies_to(context):
        return False
    if context.instrument_id is not None:
        spec_iid = spec.parameters.get("instrument_id")
        if spec_iid is not None and str(spec_iid) != str(context.instrument_id):
            return False
    return True


def resolve_specification(
    source: SpecificationRegistry | Iterable[SpecificationCandidate | ProductSpecification],
    context: SpecificationContext = SpecificationContext(),
    *,
    overrides: Iterable[EffectiveSpecificationOverride] = (),
    override_policy: OverridePolicyConfig | None = None,
    mandatory_constraints: Iterable[MandatoryConstraint] = (),
    allow_generic_defaults: bool = False,
) -> ResolvedSpecificationResult:
    """Resolve a complete, conflict-free specification using the 8-level precedence hierarchy."""
    if not isinstance(context, SpecificationContext):
        raise TypeError("context must be a SpecificationContext")

    raw_candidates: list[SpecificationCandidate] = []
    if isinstance(source, SpecificationRegistry):
        for spec in source.snapshot().specifications:
            raw_candidates.append(
                SpecificationCandidate(
                    specification=spec,
                    level=_infer_level_from_spec(spec),
                    source_id="registry",
                )
            )
    else:
        for item in source:
            if isinstance(item, SpecificationCandidate):
                raw_candidates.append(item)
            elif isinstance(item, ProductSpecification):
                raw_candidates.append(
                    SpecificationCandidate(
                        specification=item,
                        level=_infer_level_from_spec(item),
                    )
                )
            else:
                raise TypeError(f"Expected SpecificationCandidate or ProductSpecification, got {type(item).__name__}")

    trace: list[str] = []
    warnings: list[str] = []

    eligible: list[SpecificationCandidate] = []
    for cand in raw_candidates:
        if cand.level is SpecificationResolutionLevel.GENERIC_DEFAULT and not allow_generic_defaults:
            trace.append(f"skipped_generic_default:{cand.specification.specification_id}")
            continue
        if _matches_context(cand.specification, context):
            eligible.append(cand)
        else:
            trace.append(f"filtered_context:{cand.specification.specification_id}")

    if not eligible:
        raise LookupError("No applicable specification candidate matched the requested context")

    # Sort by precedence rank (lowest rank integer = highest precedence)
    eligible.sort(key=lambda c: (_LEVEL_RANK[c.level], 0 if c.mandatory else 1, str(c.specification.specification_id)))
    best_rank = _LEVEL_RANK[eligible[0].level]
    top_tier = [c for c in eligible if _LEVEL_RANK[c.level] == best_rank]

    # Mandatory candidates at top tier beat non-mandatory candidates, but two distinct mandatory
    # or two distinct non-mandatory candidates at the same level are an explicit conflict!
    mandatory_top = [c for c in top_tier if c.mandatory]
    if mandatory_top:
        top_tier = mandatory_top

    if len(top_tier) > 1:
        distinct_fps = {compute_spec_fingerprint(c.specification) for c in top_tier}
        if len(distinct_fps) > 1:
            ids = ", ".join(
                f"{c.specification.specification_id}@{c.specification.version}" for c in top_tier
            )
            raise SpecificationConflictError(
                f"Conflicting specification candidates at precedence level {top_tier[0].level.value!r}: {ids}",
                candidates=tuple(top_tier),
            )

    winner = top_tier[0]
    trace.append(f"selected:{winner.level.value}:{winner.specification.specification_id}@{winner.specification.version}")
    if winner.level is SpecificationResolutionLevel.GENERIC_DEFAULT:
        warnings.append(
            f"Resolved via generic default {winner.specification.specification_id}@{winner.specification.version}"
        )

    # Apply permitted contract-specific / effective-dated overrides (Level 2)
    override_tuple = tuple(overrides)
    if override_tuple:
        ovr_res = apply_specification_overrides(
            winner.specification,
            override_tuple,
            effective_date=context.effective_date,
            as_of=context.as_of,
            contract_id=str(context.contract_id) if context.contract_id is not None else None,
            policy=override_policy,
        )
        final_spec = ovr_res.effective_specification
        applied_overrides = ovr_res.applied_overrides
        if applied_overrides:
            trace.append(f"applied_overrides:{','.join(o.override_id for o in applied_overrides)}")
    else:
        final_spec = winner.specification
        applied_overrides = ()

    # Enforce mandatory contractual or venue constraints (Level 1 — overrides cannot bypass!)
    for constraint in mandatory_constraints:
        if not isinstance(constraint, MandatoryConstraint):
            raise TypeError("mandatory_constraints must contain MandatoryConstraint instances")
        actual = _read_path(final_spec, constraint.field_path)
        if actual != constraint.expected_value:
            raise MandatoryConstraintViolationError(
                f"Mandatory constraint {constraint.constraint_id!r} violated on "
                f"{'.'.join(constraint.field_path)}: expected {constraint.expected_value!r}, got {actual!r}"
            )
        trace.append(f"verified_mandatory:{constraint.constraint_id}")

    return ResolvedSpecificationResult(
        specification=final_spec,
        matched_level=winner.level,
        source_id=winner.source_id,
        applied_overrides=applied_overrides,
        resolution_path=tuple(trace),
        warnings=tuple(warnings),
        fingerprint=compute_spec_fingerprint(final_spec),
        effective_date=context.effective_date,
        as_of=context.as_of,
    )
