"""Derived-observation provenance assembly propagating upstream inputs, attributions, and licences (Section 40)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from .attribution import AttributionRecord, merge_attributions
from .licence_metadata import LicenceMetadata
from .lineage import ObservationLineage
from .types import ObservationProvenance, VerificationStatus, _opt_text

__all__ = (
    "DerivationProvenance",
    "build_derivation_provenance",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DerivationProvenance:
    """Complete provenance package for a derived/aggregated observation (e.g. monthly average)."""

    derived_observation_id: str
    formula_reference: str
    lineage: ObservationLineage
    provenance: ObservationProvenance
    upstream_attributions: tuple[AttributionRecord, ...] = ()
    upstream_licences: tuple[LicenceMetadata, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "derived_observation_id", _text(self.derived_observation_id, "derived_observation_id"))
        object.__setattr__(self, "formula_reference", _text(self.formula_reference, "formula_reference"))
        if not isinstance(self.lineage, ObservationLineage):
            raise TypeError("lineage must be an ObservationLineage")
        if not isinstance(self.provenance, ObservationProvenance):
            raise TypeError("provenance must be an ObservationProvenance")
        object.__setattr__(self, "upstream_attributions", merge_attributions(self.upstream_attributions))
        for lic in self.upstream_licences:
            if not isinstance(lic, LicenceMetadata):
                raise TypeError("All upstream_licences must be LicenceMetadata instances")
        object.__setattr__(self, "upstream_licences", tuple(self.upstream_licences))


def build_derivation_provenance(
    *,
    derived_observation_id: str,
    formula_reference: str,
    lineage: ObservationLineage,
    provider_id: str = "commodex.internal",
    source_reference: str = "commodex.derived",
    methodology_reference: str | None = None,
    methodology_version: str | None = None,
    calculated_at: datetime | UTCTimestamp | None = None,
    verification_status: VerificationStatus | str = VerificationStatus.SELF_REPORTED,
    upstream_attributions: Sequence[AttributionRecord] = (),
    upstream_licences: Sequence[LicenceMetadata] = (),
) -> DerivationProvenance:
    """Assemble a :class:`DerivationProvenance` automatically propagating input & transformation references."""
    if not isinstance(lineage, ObservationLineage):
        raise TypeError("lineage must be an ObservationLineage")

    lic_refs = sorted({lic.licence_reference for lic in upstream_licences})
    combined_licence_ref = ",".join(lic_refs) if lic_refs else None

    prov = ObservationProvenance(
        provider_id=provider_id,
        source_reference=source_reference,
        source_observation_id=derived_observation_id,
        methodology_reference=_opt_text(methodology_reference, "methodology_reference") or formula_reference,
        methodology_version=methodology_version,
        publication_timestamp=calculated_at,
        retrieval_timestamp=calculated_at,
        observation_revision=0,
        input_references=lineage.selected_observation_ids,
        transformation_references=lineage.transformation_history.transformation_references,
        verification_status=verification_status,
        licence_reference=combined_licence_ref,
        implementation_version=lineage.implementation_version,
        knowledge_time_cutoff=lineage.knowledge_time_cutoff,
    )
    return DerivationProvenance(
        derived_observation_id=derived_observation_id,
        formula_reference=formula_reference,
        lineage=lineage,
        provenance=prov,
        upstream_attributions=tuple(upstream_attributions),
        upstream_licences=tuple(upstream_licences),
    )
