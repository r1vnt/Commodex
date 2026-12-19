"""Tests for Section 18 physical commodity quality and assay observables (`commodex.instruments.observables.quality`)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import importlib

import pytest

from commodex.instruments.observables.quality import (
    AssayStage,
    CertificationStatus,
    CommodityQualitySector,
    DetectionLimit,
    DetectionLimitKind,
    DetectionStatus,
    InspectionStage,
    QualityMeasurementBasis,
    QualityObservation,
    QualityObservationRegistry,
    QualityObservationStatus,
    api_gravity_to_specific_gravity,
    apply_quality_correction,
    compare_assay_attributes,
    compute_composite_measurement,
    convert_concentration_as_received_to_dry,
    convert_concentration_dry_to_as_received,
    create_above_quantification_limit_observation,
    create_api_gravity_observation,
    create_below_detection_limit_observation,
    create_calorific_value_observation,
    create_certification_observation,
    create_composite_sample,
    create_composition_observation,
    create_contaminant_observation,
    create_density_observation,
    create_final_assay,
    create_grading_observation,
    create_inspection_record,
    create_laboratory_result,
    create_laboratory_uncertainty,
    create_moisture_observation,
    create_precious_metal_fineness_observation,
    create_preliminary_assay,
    create_purity_observation,
    create_quality_observation,
    create_sample_record,
    create_sulphur_observation,
    create_umpire_assay,
    create_wobbe_index_observation,
    fineness_to_purity_percent,
    get_assay_attribute,
    is_censored_observation,
    is_certification_valid_as_of,
    mark_observation_disputed,
    measurements_consistent_within_uncertainty,
    normalise_composition,
    purity_percent_to_fineness,
    require_quantified_value,
    specific_gravity_to_api_gravity,
    uncertainty_interval,
    validate_assay_record,
    validate_composition_observation,
    validate_quality_observation,
)

QUALITY_MODULES = (
    "__init__",
    "base",
    "types",
    "enums",
    "measurements",
    "assay",
    "sampling",
    "composition",
    "purity",
    "moisture",
    "density",
    "calorific_value",
    "sulphur",
    "contaminants",
    "grading",
    "certification",
    "inspection",
    "measurement_basis",
    "laboratory_results",
    "uncertainty",
    "detection_limits",
    "corrections",
    "validation",
)


def test_all_twenty_three_quality_modules_importable() -> None:
    for mod in QUALITY_MODULES:
        target = (
            "commodex.instruments.observables.quality"
            if mod == "__init__"
            else f"commodex.instruments.observables.quality.{mod}"
        )
        assert importlib.import_module(target) is not None


def test_detection_limits_never_silently_represented_as_zero_and_uncertainty() -> None:
    t_samp = datetime(2027, 6, 1, 8, 0, tzinfo=timezone.utc)
    t_test = datetime(2027, 6, 2, 10, 0, tzinfo=timezone.utc)
    t_rep = datetime(2027, 6, 2, 16, 0, tzinfo=timezone.utc)

    # Below detection limit (< 0.5 ppm mercury) MUST keep measured_value=None (never exact 0)
    bdl = create_below_detection_limit_observation(
        "mercury",
        detection_limit=Decimal("0.5"),
        measurement_unit="ppm",
        limit_kind=DetectionLimitKind.METHOD_DETECTION_LIMIT,
        method_reference="ASTM_D7622",
        sample_reference="SMP-01",
        sampled_at=t_samp,
        tested_at=t_test,
        reported_at=t_rep,
        laboratory_reference="LAB_A",
    )
    assert is_censored_observation(bdl) is True
    assert bdl.measured_value is None
    assert bdl.detection_status is DetectionStatus.BELOW_DETECTION_LIMIT
    assert bdl.detection_limit is not None and bdl.detection_limit.limit_value == Decimal("0.5")

    with pytest.raises(ValueError, match="refusing to substitute an exact numeric value"):
        require_quantified_value(bdl)

    # Cannot construct a BDL observation carrying measured_value=Decimal("0")
    with pytest.raises(ValueError, match="never represent < LOD as exact zero"):
        QualityObservation(
            attribute_reference="mercury",
            measured_value=Decimal("0"),
            measurement_unit="ppm",
            detection_status=DetectionStatus.BELOW_DETECTION_LIMIT,
            detection_limit=DetectionLimit(limit_value=Decimal("0.5"), unit="ppm"),
        )

    # Above quantification limit (> 5000 ppm)
    aql = create_above_quantification_limit_observation(
        "arsenic",
        upper_limit=Decimal("5000"),
        measurement_unit="ppm",
        method_reference="ICP-OES",
    )
    assert aql.detection_status is DetectionStatus.ABOVE_QUANTIFICATION_LIMIT
    assert aql.measured_value is None

    # Laboratory uncertainty & consistency check
    u1 = create_laboratory_uncertainty(Decimal("0.05"), unit="wt%", coverage_factor=Decimal("2"))
    u2 = create_laboratory_uncertainty(Decimal("0.05"), unit="wt%", coverage_factor=Decimal("2"))
    s1 = create_sulphur_observation(
        measured_value=Decimal("0.48"),
        measurement_unit="wt%",
        uncertainty=u1,
        sampled_at=t_samp,
        tested_at=t_test,
        reported_at=t_rep,
        laboratory_reference="LAB_A",
        measurement_method_reference="ASTM_D4294",
    )
    s2 = create_sulphur_observation(measured_value=Decimal("0.60"), measurement_unit="wt%", uncertainty=u2)
    assert uncertainty_interval(s1) == (Decimal("0.38"), Decimal("0.58"))
    assert measurements_consistent_within_uncertainty(s1, s2) is True
    assert (
        validate_quality_observation(s1, require_laboratory_provenance=True, require_uncertainty=True).is_valid
        is True
    )


def test_wet_dry_basis_sampling_composite_assays_disputes_and_corrections() -> None:
    t1 = datetime(2027, 6, 1, 9, 0, tzinfo=timezone.utc)
    t2 = datetime(2027, 6, 1, 12, 0, tzinfo=timezone.utc)
    t3 = datetime(2027, 6, 2, 15, 0, tzinfo=timezone.utc)

    # Wet (as-received) <-> Dry concentration conversion (coal ash: 9% AR with 10% moisture -> 10% dry!)
    ash_ar = create_contaminant_observation(
        "ash",
        measured_value=Decimal("9.0"),
        measurement_unit="wt%",
        measurement_basis=QualityMeasurementBasis.AS_RECEIVED,
        sample_reference="SMP-1",
    )
    ash_dry = convert_concentration_as_received_to_dry(ash_ar, moisture_fraction=Decimal("0.10"))
    assert ash_dry.measurement_basis is QualityMeasurementBasis.DRY
    assert ash_dry.measured_value == Decimal("10")
    back_ar = convert_concentration_dry_to_as_received(ash_dry, moisture_fraction=Decimal("0.10"))
    assert back_ar.measured_value == Decimal("9.00")

    # Multiple samples & composite sample weighted aggregation
    rec1 = create_sample_record("SMP-1", sample_location="HOLD_1", sampled_at=t1)
    rec2 = create_sample_record("SMP-2", sample_location="HOLD_2", sampled_at=t2)
    comp_rec = create_composite_sample(
        "SMP-COMP",
        sample_location="CARGO_COMPOSITE",
        sampled_at=t2,
        component_sample_ids=(rec1.sample_id, rec2.sample_id),
        component_weights={"SMP-1": Decimal("0.6"), "SMP-2": Decimal("0.4")},
    )
    assert len(comp_rec.component_sample_ids) == 2

    cu1 = create_purity_observation(attribute_reference="copper_grade", measured_value=Decimal("28.0"), sample_reference="SMP-1")
    cu2 = create_purity_observation(attribute_reference="copper_grade", measured_value=Decimal("30.0"), sample_reference="SMP-2")
    comp_cu = compute_composite_measurement((cu1, cu2), composite_sample_reference="SMP-COMP", weights=(Decimal("0.6"), Decimal("0.4")))
    assert comp_cu.measured_value == Decimal("28.8")

    # Preliminary, final, and umpire assays + dispute & correction
    prelim = create_preliminary_assay("ASSAY-PRELIM", observations=(cu1,), lot_reference="LOT-1")
    final = create_final_assay("ASSAY-FINAL", observations=(cu2,), lot_reference="LOT-1")
    umpire = create_umpire_assay("ASSAY-UMPIRE", observations=(comp_cu,), lot_reference="LOT-1")
    assert prelim.assay_stage is AssayStage.PROVISIONAL
    assert final.assay_stage is AssayStage.FINAL
    assert umpire.assay_stage is AssayStage.UMPIRE
    assert get_assay_attribute(final, "copper_grade") == cu2
    assert compare_assay_attributes(final, prelim, attribute_reference="copper_grade") == Decimal("2.0")

    disputed_cu = mark_observation_disputed(cu1, reason="Split exceeds umpire limit", umpire_pending=True)
    assert disputed_cu.is_disputed is True
    assert validate_quality_observation(disputed_cu, allow_disputed=False).is_valid is False
    assert validate_quality_observation(disputed_cu, allow_disputed=True).is_valid is True

    corr = apply_quality_correction(cu1, corrected_value=Decimal("28.4"), revised_at=t3, reason="Recalibrated titration")
    assert corr.delta == Decimal("0.4")
    assert corr.corrected_observation.status is QualityObservationStatus.CORRECTED

    # Lab report, inspection, certification, and registry
    lab_rep = create_laboratory_result("LABREP-1", laboratory_reference="LAB_A", assays=(final,), reported_at=t3)
    insp = create_inspection_record(
        "INSP-1",
        inspector_reference="SURVEYOR_X",
        inspection_stage=InspectionStage.LOAD_PORT,
        location="ROTTERDAM",
        inspected_at=t1,
        sample_ids=(comp_rec.sample_id,),
        assay_ids=(final.assay_id,),
    )
    cert = create_certification_observation(
        "CERT-1",
        scheme="SUSTAINABILITY_STD",
        issuer="CERT_BODY",
        certification_status=CertificationStatus.CERTIFIED,
        issued_at=t1,
        valid_until=t3,
    )
    assert is_certification_valid_as_of(cert, as_of=t2) is True
    assert lab_rep.report_id == "LABREP-1" and insp.inspection_id == "INSP-1"
    assert validate_assay_record(final).is_valid is True

    reg = QualityObservationRegistry()
    reg.add_assay(final)
    assert reg.get_assay("ASSAY-FINAL") == final


def test_commodity_specific_quality_attributes_composition_density_calorific_purity_and_grading() -> None:
    # API gravity <-> Specific gravity exact formula
    sg = api_gravity_to_specific_gravity(Decimal("38.5"))
    assert abs(specific_gravity_to_api_gravity(sg) - Decimal("38.5")) < Decimal("1e-24")
    assert create_api_gravity_observation(api_gravity=Decimal("38.5")).measurement_unit == "degAPI"
    assert create_density_observation(measured_value=Decimal("832.4")).measurement_unit == "kg/m^3"

    # Precious metal fineness <-> purity %
    assert fineness_to_purity_percent(Decimal("999.5")) == Decimal("99.95")
    assert purity_percent_to_fineness(Decimal("99.95")) == Decimal("999.5")
    assert create_precious_metal_fineness_observation(fineness=Decimal("999.5")).measurement_unit == "permille"

    # Moisture, calorific value, Wobbe index, grading
    assert create_moisture_observation(measured_value=Decimal("12.5")).measured_value == Decimal("12.5")
    assert create_calorific_value_observation(measured_value=Decimal("6000")).measured_value == Decimal("6000")
    assert create_wobbe_index_observation(measured_value=Decimal("51.2")).measured_value == Decimal("51.2")

    grading = create_grading_observation(
        "GRD-COFFEE-1",
        observed_grade="WASHED_ARABICA_EP",
        commodity_sector=CommodityQualitySector.COFFEE,
        origin_region="COLOMBIA",
        defect_count=4,
    )
    assert grading.defect_count == 4

    # Gas / LNG composition & explicit normalisation
    comp = create_composition_observation(
        "COMP-LNG-1",
        components={"CH4": Decimal("92.0"), "C2H6": Decimal("5.0"), "C3H8": Decimal("2.0"), "N2": Decimal("0.8")},
        unit="mol%",
        commodity_sector=CommodityQualitySector.LNG,
    )
    assert comp.total_concentration == Decimal("99.8")
    assert validate_composition_observation(comp, expected_total=Decimal("100"), tolerance=Decimal("0.5")).is_valid is True
    norm_comp = normalise_composition(comp)
    assert abs(norm_comp.total_concentration - Decimal("100")) < Decimal("1e-24")
    assert create_quality_observation("protein", measured_value=Decimal("12.8"), measurement_unit="%").measured_value == Decimal("12.8")
