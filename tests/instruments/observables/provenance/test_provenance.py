"""Unit tests for Section 40 — Provenance (observables/provenance/)."""

from __future__ import annotations

import importlib
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.observables.provenance import (
    AttributionRecord,
    ExcludedObservationRef,
    LicenceMetadata,
    LineageInputRef,
    MethodologyMetadata,
    ObservationLineage,
    ObservationProvenance,
    ObservationSource,
    ProviderCategory,
    ProviderIdentity,
    QualityFlag,
    QualityFlagSeverity,
    TransformationHistory,
    TransformationStep,
    UsageScopeTag,
    VerificationRecord,
    VerificationStatus,
    build_derivation_provenance,
    build_provenance_audit_record,
    is_verified,
    merge_attributions,
    reconstruct_lineage_summary,
    summarize_quality_flags,
    validate_derivation_provenance,
    validate_lineage,
    validate_provenance,
)


def _utc(y: int, m: int, d: int, h: int = 12) -> datetime:
    return datetime(y, m, d, h, 0, tzinfo=timezone.utc)


def test_all_fifteen_provenance_modules_importable() -> None:
    modules = (
        "__init__",
        "base",
        "types",
        "source",
        "provider",
        "methodology",
        "lineage",
        "transformation_history",
        "derivation",
        "verification",
        "attribution",
        "licence_metadata",
        "quality_flags",
        "audit",
        "validation",
    )
    for mod in modules:
        name = (
            "commodex.instruments.observables.provenance"
            if mod == "__init__"
            else f"commodex.instruments.observables.provenance.{mod}"
        )
        imported = importlib.import_module(name)
        assert imported is not None


def test_section_40_1_provenance_attributes_licence_guard_and_verification() -> None:
    prov = ObservationProvenance(
        provider_id="PRA_EXAMPLE",
        source_reference="FEED.PRA.CRUDE.DAILY",
        source_observation_id="PRA-20260701-001",
        methodology_reference="METH.DATED_CRUDE_ASSESSMENT",
        methodology_version="2026.2",
        publication_timestamp=_utc(2026, 7, 1, 17),
        retrieval_timestamp=_utc(2026, 7, 1, 17),
        source_version="v3",
        observation_revision=1,
        input_references=(),
        transformation_references=("TX.UNIT_NORM",),
        verification_status=VerificationStatus.PROVIDER_CONFIRMED,
        licence_reference="LIC-PRA-INTERNAL-2026",
    )
    assert prov.provider_id == "PRA_EXAMPLE"
    assert prov.observation_revision == 1
    assert validate_provenance(prov, require_methodology=True, require_licence=True).is_valid

    # Causal anomaly caught: retrieved before published
    bad_prov = ObservationProvenance(
        provider_id="PRA_EXAMPLE",
        source_reference="FEED.PRA.CRUDE.DAILY",
        publication_timestamp=_utc(2026, 7, 1, 18),
        retrieval_timestamp=_utc(2026, 7, 1, 17),
    )
    rep = validate_provenance(bad_prov)
    assert not rep.is_valid
    assert any(i.code == "RETRIEVED_BEFORE_PUBLISHED" for i in rep.errors)

    # Declarative licence metadata NEVER claims automatic legal redistribution determination
    lic = LicenceMetadata(
        licence_reference="LIC-PRA-INTERNAL-2026",
        provider_id="PRA_EXAMPLE",
        licence_name="Internal Valuation & Settlement Feed",
        usage_tags=(
            UsageScopeTag.INTERNAL_VALUATION,
            UsageScopeTag.CONTRACTUAL_SETTLEMENT,
            UsageScopeTag.EXTERNAL_DISTRIBUTION_REQUIRES_LEGAL_REVIEW,
        ),
        redistribution_note="Contact legal before any external distribution",
    )
    assert lic.legal_redistribution_determined is False
    with pytest.raises(ValueError, match="legal redistribution permissions"):
        LicenceMetadata(
            licence_reference="LIC-BAD",
            provider_id="PRA_EXAMPLE",
            legal_redistribution_determined=True,
        )

    # Source, provider, methodology, verification & quality flags
    src = ObservationSource(source_reference="FEED.PRA.CRUDE.DAILY", provider_id="PRA_EXAMPLE", channel="SFTP")
    pid = ProviderIdentity(
        provider_id="PRA_EXAMPLE",
        name="Example Price Reporting Agency",
        category=ProviderCategory.PRICE_REPORTING_AGENCY,
        is_official_benchmark_administrator=True,
    )
    meth = MethodologyMetadata(
        methodology_reference="METH.DATED_CRUDE_ASSESSMENT",
        methodology_version="2026.2",
        effective_from=date(2026, 1, 1),
    )
    ver = VerificationRecord(
        verification_id="ver-1",
        observation_id="PRA-20260701-001",
        status=VerificationStatus.INDEPENDENTLY_VERIFIED,
        verified_by="middle_office_qa",
        verified_at=_utc(2026, 7, 1, 18),
    )
    assert is_verified(ver) is True
    assert src.provider_id == pid.provider_id
    assert meth.methodology_version == "2026.2"

    qf = summarize_quality_flags(
        (
            QualityFlag(code="LATE_PUB", severity=QualityFlagSeverity.WARNING, message="Published 15m late"),
            QualityFlag(code="AUDIT_OK", severity=QualityFlagSeverity.INFO, message="Checked"),
        )
    )
    assert qf.warning_count == 1
    assert not qf.has_blocking_errors


def test_section_40_2_monthly_average_lineage_full_reconstruction_and_audit() -> None:
    cutoff = _utc(2026, 7, 31, 20)
    history = TransformationHistory().append(
        TransformationStep(
            step_id="step-1",
            transformation_reference="TX.CURRENCY_NORM.USD",
            operation_name="currency_conversion",
            input_unit="EUR/MWh",
            output_unit="USD/MWh",
            input_currency="EUR",
            output_currency="USD",
            implementation_version="commodex-0.1.0",
        )
    ).append(
        TransformationStep(
            step_id="step-2",
            transformation_reference="TX.AGG.ARITHMETIC_MEAN",
            operation_name="arithmetic_mean",
            input_unit="USD/MWh",
            output_unit="USD/MWh",
            input_currency="USD",
            output_currency="USD",
            implementation_version="commodex-0.1.0",
        )
    )

    lineage = ObservationLineage(
        lineage_id="lin-avg-jul26",
        target_observation_id="DERIVED.GAS.AVG.JUL26",
        selected_inputs=(
            LineageInputRef(
                observation_id="daily-2026-07-01-v1",
                observable_reference="BENCHMARK.GAS.DAILY",
                revision_number=1,
                unit="USD/MWh",
                currency="USD",
                weight=Decimal("1"),
                knowledge_time=_utc(2026, 7, 2, 9),
            ),
            LineageInputRef(
                observation_id="daily-2026-07-02-v0",
                observable_reference="BENCHMARK.GAS.DAILY",
                revision_number=0,
                unit="USD/MWh",
                currency="USD",
                weight=Decimal("1"),
                knowledge_time=_utc(2026, 7, 2, 18),
            ),
        ),
        excluded_inputs=(
            ExcludedObservationRef(
                observation_id="daily-2026-07-01-v0",
                observable_reference="BENCHMARK.GAS.DAILY",
                revision_number=0,
                exclusion_reason="Superseded by revision 1",
            ),
            ExcludedObservationRef(
                observation_id="daily-2026-07-03-prelim",
                observable_reference="BENCHMARK.GAS.DAILY",
                revision_number=0,
                exclusion_reason="Preliminary observation excluded under FINAL_ONLY policy",
            ),
        ),
        revision_policy="latest_available",
        weighting_convention="equal_calendar_day_weights",
        missing_data_policy="error",
        knowledge_time_cutoff=cutoff,
        output_unit="USD/MWh",
        output_currency="USD",
        implementation_version="commodex-0.1.0",
        transformation_history=history,
    )

    # Verify all 8 Section 40.2 reconstruction items are explicitly present
    summary = reconstruct_lineage_summary(lineage)
    assert summary["selected_observations"] == ("daily-2026-07-01-v1", "daily-2026-07-02-v0")
    assert summary["selected_revisions"] == {"daily-2026-07-01-v1": 1, "daily-2026-07-02-v0": 0}
    assert len(summary["excluded_observations"]) == 2
    assert summary["input_units"] == ("USD/MWh",)
    assert summary["input_currencies"] == ("USD",)
    assert summary["weighting_convention"] == "equal_calendar_day_weights"
    assert summary["missing_data_policy"] == "error"
    assert summary["knowledge_time_cutoff"] == cutoff.isoformat()
    assert summary["implementation_version"] == "commodex-0.1.0"
    assert validate_lineage(lineage, require_knowledge_cutoff=True).is_valid

    # Build full derivation provenance with merged upstream attributions & licences
    attr1 = AttributionRecord(
        provider_id="PRA_A",
        attribution_text="Data courtesy of PRA_A",
        source_references=("FEED.GAS.A",),
    )
    attr2 = AttributionRecord(
        provider_id="PRA_A",
        attribution_text="Data courtesy of PRA_A",
        source_references=("FEED.GAS.B",),
    )
    assert len(merge_attributions((attr1, attr2))) == 1

    lic = LicenceMetadata(licence_reference="LIC-PRA-A-2026", provider_id="PRA_A")
    deriv = build_derivation_provenance(
        derived_observation_id="DERIVED.GAS.AVG.JUL26",
        formula_reference="MONTHLY_ARITHMETIC_AVERAGE",
        lineage=lineage,
        calculated_at=cutoff,
        upstream_attributions=(attr1, attr2),
        upstream_licences=(lic,),
    )
    assert deriv.provenance.input_references == ("daily-2026-07-01-v1", "daily-2026-07-02-v0")
    assert deriv.provenance.transformation_references == ("TX.CURRENCY_NORM.USD", "TX.AGG.ARITHMETIC_MEAN")
    assert deriv.provenance.licence_reference == "LIC-PRA-A-2026"
    assert validate_derivation_provenance(deriv, require_knowledge_cutoff=True).is_valid

    # Audit record deterministic fingerprinting
    audit1 = build_provenance_audit_record(
        observation_id="DERIVED.GAS.AVG.JUL26",
        provenance=deriv.provenance,
        lineage=lineage,
        licence=lic,
    )
    audit2 = build_provenance_audit_record(
        observation_id="DERIVED.GAS.AVG.JUL26",
        provenance=deriv.provenance,
        lineage=lineage,
        licence=lic,
    )
    assert audit1.audit_fingerprint == audit2.audit_fingerprint

    # Validation catches look-ahead input violating knowledge_time_cutoff
    bad_lineage = ObservationLineage(
        lineage_id="lin-bad",
        target_observation_id="DERIVED.BAD",
        selected_inputs=(
            LineageInputRef(
                observation_id="future-obs",
                observable_reference="BENCHMARK.GAS.DAILY",
                knowledge_time=_utc(2026, 8, 5, 12),
            ),
        ),
        knowledge_time_cutoff=cutoff,
        implementation_version="commodex-0.1.0",
    )
    v_bad = validate_lineage(bad_lineage, require_knowledge_cutoff=True)
    assert not v_bad.is_valid
    assert any(i.code == "INPUT_EXCEEDS_KNOWLEDGE_CUTOFF" for i in v_bad.errors)
