from dataclasses import replace
from datetime import date
from decimal import Decimal as D
import json

import pytest

from commodex.core.conventions import quality as core
from commodex.instruments import specifications as sp
from commodex.instruments.specifications import quality as q

Status = q.ComplianceStatus
M = q.QualityMeasurement
A = q.QualityAttributeSpec
LIMIT = q.QualityLimits(maximum=D("0.5"))
SULPHUR = A("sulphur", unit="percent", basis="mass", limits=LIMIT)
OIL = q.CommodityGrade("ORG:A", "crude_oil", "Example", [SULPHUR])
SAMPLE = {"sulphur": M(5000, "ppm", "mass")}


def test_basis_aware_unit_boundaries():
    assert OIL.validate(SAMPLE).status == Status.COMPLIANT
    assert SAMPLE["sulphur"].value_in("%", "mass") == D(".5")
    assert OIL.validate({"sulphur": M(5001, "ppm", "mass")}).status == Status.NON_COMPLIANT
    strict = replace(SULPHUR, limits=replace(LIMIT, include_maximum=False))
    assert replace(OIL, attributes=[strict]).validate(SAMPLE).status == Status.NON_COMPLIANT
    for evidence in (None, 5000, M(5000, "ppm"), M(5000, "ppm", "volume"), M(5, "kg", "mass")):
        assert OIL.validate({"sulphur": evidence}).status == Status.INSUFFICIENT_INFORMATION
    with pytest.raises(ValueError):
        M(1, "pct_vol", "mass")
    with pytest.raises(ValueError):
        q.QualityLimits(minimum=3, maximum=3, include_minimum=False)
    with pytest.raises(ValueError):
        q.QualityLimits(minimum=2, target=1)


def test_range_dimensions_and_target():
    attrs = [
        A("gravity", "range", "degAPI", limits=q.QualityLimits(minimum=10, maximum=60, target=35)),
        A("length", "physical_dimension", "mm", limits=q.QualityLimits(target=100)),
        A("mass", "measured_quantity", "kg", limits=q.QualityLimits(minimum=1)),
    ]
    grade = replace(OIL, attributes=attrs)
    observations = {"gravity": M(38, "degAPI"), "length": M(10, "cm"), "mass": M(1000, "gram")}
    assert grade.validate(observations).status == Status.COMPLIANT
    observations["length"] = M(9, "cm")
    assert grade.validate(observations).status == Status.NON_COMPLIANT


def test_composition():
    methane = A("methane", unit="mol_pct", limits=q.QualityLimits(minimum=90))
    nitrogen = A("nitrogen", unit="mol_pct", limits=q.QualityLimits(maximum=10))
    composition = q.quality_attribute("lng", "composition", unit="mol_pct",
                                      components=[methane, nitrogen], total=100)
    grade = q.CommodityGrade("GAS:X", "lng", "Test gas", [composition])
    values = {"methane": M(95, "mol_pct"), "nitrogen": M(50000, "ppm", "mole")}
    assert grade.validate({"composition": values}).status == Status.COMPLIANT
    values["nitrogen"] = M(1, "mol_pct")
    assert grade.validate({"composition": values}).status == Status.NON_COMPLIANT
    del values["nitrogen"]
    assert grade.validate({"composition": values}).status == Status.INSUFFICIENT_INFORMATION


def test_documentary_and_environmental_evidence():
    attrs = [
        A("present", "boolean", allowed_values=[True]),
        A("scheme", "categorical", allowed_values=["local"]),
        A("vintage", "enumerated", allowed_values=[2026, 2027]),
        A("certificate", "documentary"),
        A("eligible", "eligibility"),
    ]
    grade = q.CommodityGrade("REG:X", "carbon_offset", "Example", attrs, certification_ids=["audit"])
    spec = q.QualitySpecification(grade, approved_origins=["A", "B"])
    evidence = dict(present=True, scheme="local", vintage=2027, certificate="ref", eligible=True)
    assert spec.validate(evidence).status == Status.INSUFFICIENT_INFORMATION
    assert spec.validate(evidence, origin_id="A", certification_ids=[]).status == Status.NON_COMPLIANT
    assert spec.validate(evidence, origin_id="A", certification_ids=["audit"]).status == Status.COMPLIANT
    evidence["eligible"] = False
    assert spec.validate(evidence, origin_id="A", certification_ids=["audit"]).status == Status.NON_COMPLIANT
    del evidence["eligible"]
    assert spec.validate(evidence, origin_id="A", certification_ids=["audit"]).status == Status.INSUFFICIENT_INFORMATION


def test_joint_conditional_rules_and_missing_predicates():
    attrs = [SULPHUR, A("ash", unit="pct_wt"), A("blended", "boolean")]
    rule = q.QualityConstraint("combined", ["ash", "sulphur"], "blended", True)
    grade = replace(OIL, attributes=attrs, constraints=[rule])
    evidence = dict(SAMPLE, ash=M(1, "pct_wt"), blended=False)
    assert grade.validate(evidence).status == Status.COMPLIANT
    evidence["blended"] = True
    assert grade.validate(evidence).status == Status.INSUFFICIENT_INFORMATION
    checks = {"combined": lambda v: v["ash"] + v["sulphur"] < D("1.5")}
    assert grade.validate(evidence, predicates=checks).status == Status.NON_COMPLIANT
    checks["combined"] = lambda v: Status.CONDITIONALLY_COMPLIANT
    assert grade.validate(evidence, predicates=checks).status == Status.CONDITIONALLY_COMPLIANT
    del evidence["ash"]
    assert grade.validate(evidence, predicates=checks).status == Status.INSUFFICIENT_INFORMATION
    assert OIL.validate({}).status == Status.INSUFFICIENT_INFORMATION


def test_versions_and_equivalence_are_explicit():
    day = date(2027, 1, 1)
    previous = replace(OIL, effective_to=day)
    current = replace(OIL, effective_from=day, version="2")
    other = replace(OIL, namespace="OTHER")
    registry = q.GradeRegistry([previous, current, other])
    assert registry.resolve("ORG:A", effective_date=day) == current
    assert registry.resolve(other.reference) == other
    assert current.validate(SAMPLE).status == Status.INSUFFICIENT_INFORMATION
    assert previous.validate(SAMPLE, effective_date=day).status == Status.NON_COMPLIANT
    with pytest.raises(ValueError, match="Ambiguous"):
        registry.resolve("ORG:A")
    with pytest.raises(ValueError, match="Duplicate"):
        registry.with_grade(previous)
    a, b = previous.reference, other.reference
    assert q.get_grade_equivalence(a, b) == q.GradeEquivalenceType.UNKNOWN
    for kind in q.GradeEquivalenceType:
        rule = q.GradeEquivalence(a, b, kind, "verify" if kind.value == "conditional" else None)
        assert q.get_grade_equivalence(a, b, [rule]) == kind
        assert q.get_grade_equivalence(b, a, [rule]) == q.GradeEquivalenceType.UNKNOWN
        assert q.get_grade_equivalence(current.reference, b, [rule]) == q.GradeEquivalenceType.UNKNOWN


def test_adjustment_delegation_and_rejection():
    rule = core.QualityAdjustmentRule(
        "threshold", threshold=D(".4"), threshold_flat_adjustment=-2, threshold_rate_per_unit=-3
    )
    rejection = core.QualityRejectionRule(maximum_limit=1)
    diff = q.QualityDifferential("sulphur", rule, rejection, "treatment")
    spec = q.QualitySpecification(OIL, [diff])
    result = spec.validate(SAMPLE)
    assert result.findings[0].evaluation.adjustment == core.evaluate_quality_adjustment(rule, D(".5"))
    assert spec.validate({"sulphur": M(2, "pct_wt")}).status == Status.NON_COMPLIANT
    assert diff.resolve_charge({"treatment": -2}) == -2
    with pytest.raises(ValueError):
        diff.resolve_charge({})
    fixed = q.QualityDifferential.fixed("sulphur", -5, "USD/tonne")
    assert fixed.evaluate(SULPHUR, 1).adjustment.value == -5
    assert q.validate_quality_substitution is core.validate_quality_substitution


def test_catalogue_and_product_roundtrip():
    assert {"crude_oil", "natural_gas", "uranium", "coffee", "carbon_offset"} <= q.QUALITY_PROFILES.keys()
    for commodity, profile in q.QUALITY_PROFILES.items():
        for key, kind in profile.items():
            if kind != "composition":
                assert q.quality_attribute(commodity, key).attribute_id == key
    quality = q.QualitySpecification(OIL, [q.QualityDifferential.fixed("sulphur", 5, "USD/bbl")])
    spec = sp.ProductSpecification(
        specification_id="test", product_id="oil", commodity_id="crude_oil", name="Oil",
        version="1", market_type="otc", instrument_type="forward", quotation={"unit": "USD/bbl"},
        quantity={"unit": "bbl"}, settlement={"type": "cash"}, lifecycle={"term": "month"},
        quality=quality,
    )
    copy = sp.ProductSpecification.from_dict(json.loads(json.dumps(spec.to_dict())))
    assert copy == spec
    assert copy.fingerprint() == spec.fingerprint()
    assert copy.is_applicable(sp.SpecificationContext(grade_id="ORG:A"))
    assert not copy.is_applicable(sp.SpecificationContext(grade_id="OTHER:A"))
    with pytest.raises(ValueError, match="commodity"):
        replace(spec, commodity_id="gold")


def test_payable_content_linear_and_impurity_rules():
    content = A("payable", unit="pct_wt", limits=q.QualityLimits(target=40, minimum=30))
    grade = q.CommodityGrade("METAL:A", "concentrates", "Example", [content])
    payable = q.QualityDifferential.payable_content("payable", D(".95"), slope=D(".01"))
    linear = q.QualityDifferential.linear("payable", 2, "USD/tonne", reference_value=40)
    impurity = q.QualityDifferential("payable", core.QualityAdjustmentRule(
        "additive_penalty", penalty_rule=core.QualityPenaltyRule(40, 3),
    ))
    for rule in (payable, linear, impurity):
        result = q.QualitySpecification(grade, [rule]).validate({"payable": M(41, "pct_wt")})
        expected = core.evaluate_quality_adjustment(rule.adjustment, 41, target_value=40)
        assert result.findings[0].evaluation.adjustment == expected


def test_assay_method_and_basis_are_not_guessed():
    dry = q.QualityMeasurementBasisRule("dry", test_method_standard="TEST")
    grade = replace(OIL, attributes=[replace(SULPHUR, basis=dry)])
    assay = q.AssayRecord("assay", "final", {"sulphur": 5000}, basis=dry)
    for basis, expected in ((dry, Status.COMPLIANT), (None, Status.INSUFFICIENT_INFORMATION),
                            (replace(dry, basis="as_received"), Status.INSUFFICIENT_INFORMATION)):
        evidence = q.assay_measurements(replace(assay, basis=basis), {"sulphur": "ppm"})
        assert grade.validate(evidence).status == expected
