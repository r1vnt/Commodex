"""Tests for commodex.instruments.base.constraints (Sections 23.1-23.4)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from commodex.core.calendar.types import DateRange
from commodex.core.units.types import PhysicalQuantity
from commodex.instruments.base.constraints import (
    ConstraintEvaluationStatus,
    ConstraintType,
    InstrumentConstraint,
    combine_constraints,
    detect_incompatible_constraints,
    evaluate_constraint,
    evaluate_constraints,
    get_active_constraints,
    get_constraint_violations,
    intersect_constraints,
    validate_constraint,
)


def test_section_23_1_and_23_2_all_sixteen_categories_and_generic_model() -> None:
    assert {c.value for c in ConstraintType} == {
        "minimum_quantity",
        "maximum_quantity",
        "cumulative_quantity",
        "rate",
        "inventory",
        "ramp",
        "frequency",
        "duration",
        "location",
        "grade",
        "availability",
        "price",
        "currency",
        "temporal",
        "conditional",
        "state_dependent",
    }
    assert {s.value for s in ConstraintEvaluationStatus} == {
        "satisfied",
        "violated",
        "indeterminate",
        "not_applicable",
    }

    # Section 23.2 exact constructor shape + round-trip
    c = InstrumentConstraint(
        constraint_id="GAS.DCQ.WINTER",
        constraint_type=ConstraintType.MINIMUM_QUANTITY,
        target_reference="daily_nominated_quantity",
        lower_bound=Decimal("500"),
        upper_bound=Decimal("1500"),
        unit="MWh",
        effective_period=DateRange(date(2027, 1, 1), date(2027, 4, 1)),
        condition_reference="is_winter_season",
    )
    assert c.min_value == Decimal("500")
    assert c.max_value == Decimal("1500")
    assert InstrumentConstraint.from_dict(c.to_dict()) == c
    assert validate_constraint(c).is_valid

    # Negative commodity prices are valid for PRICE constraints, but rejected for physical INVENTORY
    neg_price = InstrumentConstraint(
        constraint_id="PWR.PRICE.COLLAR",
        constraint_type=ConstraintType.PRICE,
        target_reference="spot_price",
        lower_bound=Decimal("-50"),
        upper_bound=Decimal("300"),
        currency="EUR",
    )
    assert validate_constraint(neg_price).is_valid

    bad_inv = InstrumentConstraint(
        constraint_id="STOR.BAD.NEG",
        constraint_type=ConstraintType.INVENTORY,
        lower_bound=Decimal("-10"),
        upper_bound=Decimal("100"),
        unit="MWh",
    )
    assert not validate_constraint(bad_inv).is_valid


def test_section_23_3_and_23_4_four_valued_evaluation_missing_inventory_and_state_dependent() -> None:
    inv_limit = InstrumentConstraint(
        constraint_id="STOR.MAX_INV",
        constraint_type=ConstraintType.INVENTORY,
        target_reference="storage_inventory",
        lower_bound=Decimal("0"),
        upper_bound=Decimal("100000"),
        unit="MWh",
        effective_period=DateRange(date(2027, 1, 1), date(2028, 1, 1)),
    )

    # 1. Missing inventory measurement -> INDETERMINATE (NEVER silently SATISFIED!)
    r_missing = evaluate_constraint(inv_limit, values={}, as_of_date=date(2027, 6, 15))
    assert r_missing.status is ConstraintEvaluationStatus.INDETERMINATE

    # 2. Outside effective period -> NOT_APPLICABLE
    r_outside = evaluate_constraint(inv_limit, values={"storage_inventory": Decimal("50000")}, as_of_date=date(2028, 2, 1))
    assert r_outside.status is ConstraintEvaluationStatus.NOT_APPLICABLE

    # 3. Satisfied (with Core Units conversion: 50,000,000 kWh == 50,000 MWh <= 100,000 MWh)
    r_sat = evaluate_constraint(
        inv_limit,
        values={"storage_inventory": PhysicalQuantity(Decimal("50000000"), "kWh")},
        as_of_date=date(2027, 6, 15),
    )
    assert r_sat.status is ConstraintEvaluationStatus.SATISFIED
    assert r_sat.observed_value == Decimal("50000")

    # 4. Violated with exact breach_amount
    r_viol = evaluate_constraint(inv_limit, values={"storage_inventory": Decimal("115000")}, as_of_date=date(2027, 6, 15))
    assert r_viol.status is ConstraintEvaluationStatus.VIOLATED
    assert r_viol.breach_amount == Decimal("15000")

    # 5. State-dependent storage injection rate (depends on current inventory band)
    inj_rate = InstrumentConstraint(
        constraint_id="STOR.INJ_RATE",
        constraint_type=ConstraintType.STATE_DEPENDENT,
        target_reference="injection_rate",
        unit="MW",
        parameters={
            "state_key": "storage_inventory",
            "state_schedule": (
                {"min_state": "0", "max_state": "50000", "lower_bound": "0", "upper_bound": "100"},
                {"min_state": "50001", "max_state": "100000", "lower_bound": "0", "upper_bound": "40"},
            ),
        },
    )
    assert validate_constraint(inj_rate).is_valid
    # Missing inventory state -> INDETERMINATE
    assert evaluate_constraint(inj_rate, values={"injection_rate": Decimal("50")}).status is ConstraintEvaluationStatus.INDETERMINATE
    # Low inventory (30,000 MWh) permits 80 MW (<= 100 MW) -> SATISFIED
    assert (
        evaluate_constraint(inj_rate, values={"storage_inventory": Decimal("30000"), "injection_rate": Decimal("80")}).status
        is ConstraintEvaluationStatus.SATISFIED
    )
    # High inventory (80,000 MWh) caps injection at 40 MW -> 80 MW is VIOLATED (breach = 40)
    high_res = evaluate_constraint(inj_rate, values={"storage_inventory": Decimal("80000"), "injection_rate": Decimal("80")})
    assert high_res.status is ConstraintEvaluationStatus.VIOLATED
    assert high_res.breach_amount == Decimal("40")

    # 6. Conditional constraint (False -> NOT_APPLICABLE; None -> INDETERMINATE; True -> evaluated)
    cond_c = InstrumentConstraint(
        constraint_id="COND.FORCE_MAJEURE_CAP",
        constraint_type=ConstraintType.CONDITIONAL,
        target_reference="daily_flow",
        upper_bound=Decimal("200"),
        unit="MWh",
        condition_reference="pipeline_curtailment_active",
    )
    assert evaluate_constraint(cond_c, values={"pipeline_curtailment_active": False, "daily_flow": Decimal("999")}).status is ConstraintEvaluationStatus.NOT_APPLICABLE
    assert evaluate_constraint(cond_c, values={"daily_flow": Decimal("100")}).status is ConstraintEvaluationStatus.INDETERMINATE
    assert evaluate_constraint(cond_c, values={"pipeline_curtailment_active": True, "daily_flow": Decimal("250")}).status is ConstraintEvaluationStatus.VIOLATED

    # 7. Discrete LOCATION & CURRENCY + TEMPORAL
    loc_c = InstrumentConstraint(
        constraint_id="DELIV.LOC",
        constraint_type=ConstraintType.LOCATION,
        target_reference="delivery_location",
        allowed_values=frozenset({"TTF", "THE"}),
    )
    assert evaluate_constraint(loc_c, values={"delivery_location": "TTF"}).status is ConstraintEvaluationStatus.SATISFIED
    assert evaluate_constraint(loc_c, values={"delivery_location": "NBP"}).status is ConstraintEvaluationStatus.VIOLATED

    # 8. Batch evaluation, get_active_constraints, and get_constraint_violations
    batch = evaluate_constraints(
        (inv_limit, inj_rate, loc_c),
        values={"storage_inventory": Decimal("80000"), "injection_rate": Decimal("80"), "delivery_location": "TTF"},
        as_of_date=date(2027, 6, 15),
    )
    assert batch.overall_status is ConstraintEvaluationStatus.VIOLATED
    assert batch.is_feasible is False
    assert [v.constraint_id for v in get_constraint_violations(batch)] == ["STOR.INJ_RATE"]

    active_2028 = get_active_constraints((inv_limit, loc_c), as_of_date=date(2028, 3, 1))
    assert [c.constraint_id for c in active_2028] == ["DELIV.LOC"]


def test_section_23_3_combine_intersect_and_detect_incompatible_constraints() -> None:
    c1 = InstrumentConstraint(
        constraint_id="Q.MIN",
        constraint_type=ConstraintType.MINIMUM_QUANTITY,
        target_reference="daily_qty",
        lower_bound=Decimal("500"),
        upper_bound=Decimal("1500"),
        unit="MWh",
        effective_period=DateRange(date(2027, 1, 1), date(2027, 7, 1)),
    )
    c2 = InstrumentConstraint(
        constraint_id="Q.MAX",
        constraint_type=ConstraintType.MAXIMUM_QUANTITY,
        target_reference="daily_qty",
        lower_bound=Decimal("800000"),  # 800 MWh in kWh
        upper_bound=Decimal("1200000"),  # 1200 MWh in kWh
        unit="kWh",
        effective_period=DateRange(date(2027, 4, 1), date(2027, 10, 1)),
    )

    inter = intersect_constraints(c1, c2)
    assert inter.lower_bound == Decimal("800")
    assert inter.upper_bound == Decimal("1200")
    assert inter.unit == "MWh"
    assert inter.effective_period == DateRange(date(2027, 4, 1), date(2027, 7, 1))

    combined = combine_constraints([c1], [c2])
    assert len(combined) == 2

    # Conflicting bounds on same target & overlapping period -> detected by detect_incompatible_constraints
    c_conflict = InstrumentConstraint(
        constraint_id="Q.CONFLICT",
        constraint_type=ConstraintType.MINIMUM_QUANTITY,
        target_reference="daily_qty",
        lower_bound=Decimal("2000"),
        unit="MWh",
        effective_period=DateRange(date(2027, 2, 1), date(2027, 6, 1)),
    )
    with pytest.raises(ValueError, match="Incompatible constraints"):
        intersect_constraints(c1, c_conflict)

    issues = detect_incompatible_constraints((c1, c_conflict))
    assert len(issues) == 1
    assert issues[0].code == "INCOMPATIBLE_CONSTRAINTS"

    # Same bounds in DISJOINT effective periods are NOT incompatible!
    c_later = InstrumentConstraint(
        constraint_id="Q.LATER",
        constraint_type=ConstraintType.MINIMUM_QUANTITY,
        target_reference="daily_qty",
        lower_bound=Decimal("2000"),
        unit="MWh",
        effective_period=DateRange(date(2027, 8, 1), date(2027, 12, 1)),
    )
    assert detect_incompatible_constraints((c1, c_later)) == ()
