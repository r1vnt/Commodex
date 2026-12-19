"""Consistency and completeness validation for observation provenance and lineage (Section 40)."""

from __future__ import annotations

from dataclasses import dataclass

from .derivation import DerivationProvenance
from .lineage import ObservationLineage
from .types import ObservationProvenance

__all__ = (
    "ProvenanceValidationIssue",
    "ProvenanceValidationReport",
    "validate_provenance",
    "validate_lineage",
    "validate_derivation_provenance",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ProvenanceValidationIssue:
    """Single validation finding on provenance or lineage metadata."""

    code: str
    message: str
    severity: str = "error"
    subject_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ProvenanceValidationReport:
    """Structured validation outcome for provenance objects."""

    is_valid: bool
    issues: tuple[ProvenanceValidationIssue, ...]

    @property
    def errors(self) -> tuple[ProvenanceValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "error")

    @property
    def warnings(self) -> tuple[ProvenanceValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == "warning")


def validate_provenance(
    provenance: ObservationProvenance,
    *,
    require_methodology: bool = False,
    require_licence: bool = False,
) -> ProvenanceValidationReport:
    """Validate causal timestamps and completeness of an :class:`ObservationProvenance`."""
    if not isinstance(provenance, ObservationProvenance):
        raise TypeError("provenance must be an ObservationProvenance")

    issues: list[ProvenanceValidationIssue] = []

    if (
        provenance.publication_timestamp is not None
        and provenance.retrieval_timestamp is not None
        and provenance.retrieval_timestamp < provenance.publication_timestamp
    ):
        issues.append(
            ProvenanceValidationIssue(
                code="RETRIEVED_BEFORE_PUBLISHED",
                message="retrieval_timestamp cannot precede publication_timestamp",
                subject_id=provenance.source_observation_id,
            )
        )

    if provenance.methodology_version is not None and provenance.methodology_reference is None:
        issues.append(
            ProvenanceValidationIssue(
                code="METHODOLOGY_VERSION_WITHOUT_REFERENCE",
                message="methodology_version supplied without methodology_reference",
                subject_id=provenance.source_observation_id,
            )
        )

    if require_methodology and provenance.methodology_reference is None:
        issues.append(
            ProvenanceValidationIssue(
                code="MISSING_METHODOLOGY_REFERENCE",
                message="methodology_reference is required",
                subject_id=provenance.source_observation_id,
            )
        )

    if require_licence and provenance.licence_reference is None:
        issues.append(
            ProvenanceValidationIssue(
                code="MISSING_LICENCE_REFERENCE",
                message="licence_reference is required",
                subject_id=provenance.source_observation_id,
            )
        )

    return ProvenanceValidationReport(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_lineage(
    lineage: ObservationLineage,
    *,
    require_knowledge_cutoff: bool = False,
) -> ProvenanceValidationReport:
    """Validate lineage completeness, non-overlapping selected/excluded sets, and knowledge cutoffs."""
    if not isinstance(lineage, ObservationLineage):
        raise TypeError("lineage must be an ObservationLineage")

    issues: list[ProvenanceValidationIssue] = []

    if not lineage.selected_inputs:
        issues.append(
            ProvenanceValidationIssue(
                code="EMPTY_SELECTED_INPUTS",
                message="Derived observation lineage has no selected_inputs",
                subject_id=lineage.target_observation_id,
            )
        )

    sel_keys = {(x.observation_id, x.revision_number) for x in lineage.selected_inputs}
    exc_keys = {(x.observation_id, x.revision_number) for x in lineage.excluded_inputs}
    overlap = sel_keys & exc_keys
    if overlap:
        issues.append(
            ProvenanceValidationIssue(
                code="SELECTED_AND_EXCLUDED_CONFLICT",
                message=f"Same (observation_id, revision) appears in both selected and excluded inputs: {sorted(overlap)}",
                subject_id=lineage.target_observation_id,
            )
        )

    if require_knowledge_cutoff and lineage.knowledge_time_cutoff is None:
        issues.append(
            ProvenanceValidationIssue(
                code="MISSING_KNOWLEDGE_TIME_CUTOFF",
                message="knowledge_time_cutoff is required for point-in-time reproducible lineage",
                subject_id=lineage.target_observation_id,
            )
        )

    if lineage.knowledge_time_cutoff is not None:
        for inp in lineage.selected_inputs:
            if inp.knowledge_time is not None and inp.knowledge_time > lineage.knowledge_time_cutoff:
                issues.append(
                    ProvenanceValidationIssue(
                        code="INPUT_EXCEEDS_KNOWLEDGE_CUTOFF",
                        message=(
                            f"Selected input {inp.observation_id!r} has knowledge_time "
                            f"{inp.knowledge_time.isoformat()} > cutoff {lineage.knowledge_time_cutoff.isoformat()}"
                        ),
                        subject_id=inp.observation_id,
                    )
                )

    return ProvenanceValidationReport(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_derivation_provenance(
    derivation: DerivationProvenance,
    *,
    require_knowledge_cutoff: bool = False,
) -> ProvenanceValidationReport:
    """Validate both the provenance metadata and lineage consistency of a :class:`DerivationProvenance`."""
    if not isinstance(derivation, DerivationProvenance):
        raise TypeError("derivation must be a DerivationProvenance")

    issues: list[ProvenanceValidationIssue] = []
    issues.extend(validate_provenance(derivation.provenance).issues)
    issues.extend(validate_lineage(derivation.lineage, require_knowledge_cutoff=require_knowledge_cutoff).issues)

    if set(derivation.provenance.input_references) != set(derivation.lineage.selected_observation_ids):
        issues.append(
            ProvenanceValidationIssue(
                code="PROVENANCE_LINEAGE_INPUT_MISMATCH",
                message="provenance.input_references does not match lineage.selected_observation_ids",
                subject_id=derivation.derived_observation_id,
            )
        )

    return ProvenanceValidationReport(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
