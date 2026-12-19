"""Structural, chronological, cycle, and conflict validation for revision chains (Section 37.2 & 37.3)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .revision import detect_revision_cycles
from .revision_chain import RevisionChain
from .types import RevisionRecord

__all__ = (
    "RevisionValidationIssue",
    "RevisionValidationReport",
    "validate_revision_chain",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RevisionValidationIssue:
    """Single validation issue discovered in a revision chain."""

    code: str
    message: str
    severity: str = "error"
    observation_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RevisionValidationReport:
    """Structured validation outcome for a revision chain."""

    is_valid: bool
    issues: tuple[RevisionValidationIssue, ...]

    @property
    def errors(self) -> tuple[RevisionValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "error")

    @property
    def warnings(self) -> tuple[RevisionValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "warning")


def validate_revision_chain(
    chain_or_records: RevisionChain | Sequence[RevisionRecord],
) -> RevisionValidationReport:
    """Validate append-only lineage, acyclicity, conflicts, and timestamps (Section 37.2)."""
    records = chain_or_records.records if isinstance(chain_or_records, RevisionChain) else tuple(chain_or_records)
    for r in records:
        if not isinstance(r, RevisionRecord):
            raise TypeError("All records must be RevisionRecord instances")

    issues: list[RevisionValidationIssue] = []
    if not records:
        return RevisionValidationReport(is_valid=True, issues=())

    # Series homogeneity
    ref = records[0].observable_reference
    s_key = records[0].series_key
    for r in records[1:]:
        if r.observable_reference != ref or r.series_key != s_key:
            issues.append(
                RevisionValidationIssue(
                    code="SERIES_MISMATCH",
                    message=f"Record belongs to ({r.observable_reference!r}, {r.series_key!r}), expected ({ref!r}, {s_key!r})",
                    observation_id=r.observation_id,
                )
            )

    # Duplicate IDs & duplicate revision numbers
    seen_ids: dict[str, RevisionRecord] = {}
    seen_rev_nums: set[int] = set()
    superseded_by: dict[str, str] = {}

    for r in records:
        if r.observation_id in seen_ids:
            issues.append(
                RevisionValidationIssue(
                    code="DUPLICATE_OBSERVATION_ID",
                    message=f"Duplicate observation_id {r.observation_id!r} in chain",
                    observation_id=r.observation_id,
                )
            )
        else:
            seen_ids[r.observation_id] = r

        if r.revision_number in seen_rev_nums:
            issues.append(
                RevisionValidationIssue(
                    code="DUPLICATE_REVISION_NUMBER",
                    message=f"Duplicate revision_number {r.revision_number} in chain",
                    observation_id=r.observation_id,
                )
            )
        else:
            seen_rev_nums.add(r.revision_number)

        if r.supersedes_observation_id is not None:
            if r.supersedes_observation_id in superseded_by:
                issues.append(
                    RevisionValidationIssue(
                        code="FORKED_SUPERSESSION",
                        message=(
                            f"Predecessor {r.supersedes_observation_id!r} is superseded by both "
                            f"{superseded_by[r.supersedes_observation_id]!r} and {r.observation_id!r}"
                        ),
                        observation_id=r.observation_id,
                    )
                )
            else:
                superseded_by[r.supersedes_observation_id] = r.observation_id

    # Missing predecessors
    for r in records:
        if r.supersedes_observation_id is not None and r.supersedes_observation_id not in seen_ids:
            issues.append(
                RevisionValidationIssue(
                    code="UNKNOWN_PREDECESSOR",
                    message=f"Supersedes unknown observation_id {r.supersedes_observation_id!r}",
                    observation_id=r.observation_id,
                )
            )

    # Cycle detection
    cycle = detect_revision_cycles(records)
    if cycle:
        issues.append(
            RevisionValidationIssue(
                code="REVISION_CYCLE",
                message=f"Supersession cycle detected: {' -> '.join(cycle)}",
                observation_id=cycle[0],
            )
        )

    # Root check
    roots = [r for r in records if r.supersedes_observation_id is None]
    if len(roots) == 0:
        issues.append(
            RevisionValidationIssue(
                code="MISSING_ROOT_OBSERVATION",
                message="Revision chain has no root (original) observation with supersedes_observation_id=None",
            )
        )
    elif len(roots) > 1:
        issues.append(
            RevisionValidationIssue(
                code="MULTIPLE_ROOT_OBSERVATIONS",
                message=f"Revision chain has {len(roots)} disconnected root observations",
            )
        )

    # Chronological monotonicity of publication time along revision order
    ordered = sorted(records, key=lambda r: r.revision_number)
    for prev, curr in zip(ordered, ordered[1:]):
        if curr.published_at < prev.published_at:
            issues.append(
                RevisionValidationIssue(
                    code="NON_MONOTONIC_PUBLICATION_TIME",
                    message=(
                        f"Revision {curr.revision_number} published_at ({curr.published_at.isoformat()}) "
                        f"precedes revision {prev.revision_number} ({prev.published_at.isoformat()})"
                    ),
                    observation_id=curr.observation_id,
                )
            )
        if prev.unit is not None and curr.unit is not None and prev.unit != curr.unit:
            issues.append(
                RevisionValidationIssue(
                    code="UNIT_DRIFT_ACROSS_REVISIONS",
                    message=f"Unit changed from {prev.unit!r} to {curr.unit!r}",
                    severity="warning",
                    observation_id=curr.observation_id,
                )
            )
        if prev.currency is not None and curr.currency is not None and prev.currency != curr.currency:
            issues.append(
                RevisionValidationIssue(
                    code="CURRENCY_DRIFT_ACROSS_REVISIONS",
                    message=f"Currency changed from {prev.currency!r} to {curr.currency!r}",
                    severity="warning",
                    observation_id=curr.observation_id,
                )
            )

    return RevisionValidationReport(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
