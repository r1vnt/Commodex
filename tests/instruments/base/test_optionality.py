"""Tests for commodex.instruments.base.optionality (Sections 22.1-22.3)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from commodex.instruments.base.base import CustomInstrument
from commodex.instruments.base.enums import (
    InstrumentCapability,
    InstrumentType,
    ValidationSeverity,
)
from commodex.instruments.base.optionality import (
    InstrumentOptionality,
    OptionalityAction,
    OptionalityType,
    get_eligible_actions,
    get_exercise_requirements,
    get_optionality,
    get_optionality_constraints,
    get_optionality_types,
    has_delivery_optionality,
    has_financial_optionality,
    has_quantity_optionality,
    validate_optionality,
)
from commodex.instruments.base.types import (
    InstrumentConstraint,
    InstrumentTerms,
    InstrumentVersion,
    PartyReference,
)
from commodex.instruments.specifications.identifiers import InstrumentId
from commodex.instruments.specifications.types import SpecificationReference


def test_section_22_1_and_22_2_all_fourteen_optionality_types_and_representation() -> None:
    assert {o.value for o in OptionalityType} == {
        "financial_exercise",
        "quantity_optionality",
        "timing_optionality",
        "location_optionality",
        "grade_optionality",
        "destination_optionality",
        "settlement_optionality",
        "extension_optionality",
        "cancellation_optionality",
        "storage_optionality",
        "capacity_optionality",
        "substitution_optionality",
        "make_up_rights",
        "multiple_exercise_rights",
    }

    # Section 22.2 exact constructor shape without requiring optionality_id
    dcq_constraint = InstrumentConstraint(
        constraint_id="DCQ_BOUNDS",
        constraint_type="daily_quantity",
        scope="swing",
        min_value=Decimal("500"),
        max_value=Decimal("1500"),
        unit="MWh",
    )
    swing_opt = InstrumentOptionality(
        optionality_type=OptionalityType.QUANTITY_OPTIONALITY,
        holder_reference=PartyReference(party_id="PARTY.BUYER", role="buyer"),
        exercise_rule_reference="RULE.GAS.SWING.DAILY",
        eligible_actions=(OptionalityAction.SWING_UP, OptionalityAction.SWING_DOWN, OptionalityAction.NOMINATE),
        constraints=(dcq_constraint,),
        outcome_reference="OUTCOME.DELIVERY_QUANTITY",
        notice_period_days=1,
        window_start=date(2027, 1, 1),
        window_end=date(2027, 12, 31),
    )
    assert swing_opt.optionality_id == "OPT:quantity_optionality"
    assert InstrumentOptionality.from_dict(swing_opt.to_dict()) == swing_opt
    assert validate_optionality(swing_opt).is_valid


def test_section_22_3_all_nine_functions_across_physical_and_financial_commodities() -> None:
    buyer = PartyReference(party_id="PARTY.OFFTAKER", role="buyer")

    # 1. LNG cargo supply with destination diversion, timing window, grade substitution, and make-up rights
    lng_contract = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:LNG:SPA:2027"),
        instrument_type=InstrumentType.PHYSICAL,
        specification_reference=SpecificationReference("SPEC.LNG.DES", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="lng_spa",
        terms=InstrumentTerms(
            currency="USD",
            optionalities=(
                InstrumentOptionality(
                    optionality_id="OPT.LNG.DIVERSION",
                    optionality_type=OptionalityType.DESTINATION_OPTIONALITY,
                    holder_reference=buyer,
                    exercise_rule_reference="RULE.LNG.DIVERSION.30D",
                    eligible_actions=(OptionalityAction.DIVERT_DESTINATION,),
                    notice_period_days=30,
                    outcome_reference="OUTCOME.DIVERTED_PORT",
                ),
                InstrumentOptionality(
                    optionality_id="OPT.LNG.TIMING",
                    optionality_type=OptionalityType.TIMING_OPTIONALITY,
                    holder_reference=buyer,
                    eligible_actions=(OptionalityAction.SELECT_DELIVERY_WINDOW,),
                ),
                InstrumentOptionality(
                    optionality_id="OPT.LNG.MAKEUP",
                    optionality_type=OptionalityType.MAKE_UP_RIGHTS,
                    holder_reference=buyer,
                    constraints=(
                        InstrumentConstraint(
                            constraint_id="MAKEUP_CAP",
                            constraint_type="quantity_cap",
                            scope="make_up",
                            min_value=Decimal("0"),
                            max_value=Decimal("3200000"),
                            unit="MMBtu",
                        ),
                    ),
                ),
            ),
            constraints=(
                InstrumentConstraint(
                    constraint_id="TERM_SWING_LIMIT",
                    constraint_type="annual_contract_quantity",
                    scope="optionality",
                    min_value=Decimal("20000000"),
                    max_value=Decimal("25000000"),
                    unit="MMBtu",
                ),
            ),
        ),
    )

    assert len(get_optionality(lng_contract)) == 3
    assert set(get_optionality_types(lng_contract)) == {
        OptionalityType.DESTINATION_OPTIONALITY,
        OptionalityType.TIMING_OPTIONALITY,
        OptionalityType.MAKE_UP_RIGHTS,
    }
    assert has_delivery_optionality(lng_contract) is True
    assert has_quantity_optionality(lng_contract) is True
    assert has_financial_optionality(lng_contract) is False

    actions = get_eligible_actions(lng_contract)
    assert OptionalityAction.DIVERT_DESTINATION.value in actions
    assert OptionalityAction.CLAIM_MAKE_UP.value in actions
    diversion_only = get_eligible_actions(lng_contract, optionality_type=OptionalityType.DESTINATION_OPTIONALITY)
    assert diversion_only == (OptionalityAction.DIVERT_DESTINATION.value,)

    constraints = get_optionality_constraints(lng_contract)
    assert {c.constraint_id for c in constraints} == {"MAKEUP_CAP", "TERM_SWING_LIMIT"}

    ex_reqs = get_exercise_requirements(lng_contract)
    assert len(ex_reqs) == 3
    makeup_req = next(r for r in ex_reqs if r.optionality_type is OptionalityType.MAKE_UP_RIGHTS)
    assert makeup_req.allow_multiple is True
    assert validate_optionality(lng_contract).is_valid

    # 2. Financial option with partial exercise & callable/extendible capabilities
    opt_inst = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:OPT:BRENT:2027"),
        instrument_type=InstrumentType.OPTION,
        specification_reference=SpecificationReference("SPEC.BRENT.OPT", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="bermudan_option",
        capabilities=frozenset(
            {
                InstrumentCapability.EXERCISABLE,
                InstrumentCapability.PARTIALLY_EXERCISABLE,
                InstrumentCapability.CALLABLE,
                InstrumentCapability.EXTENDIBLE,
            }
        ),
        terms=InstrumentTerms(currency="USD"),
    )
    assert has_financial_optionality(opt_inst) is True
    assert has_quantity_optionality(opt_inst) is False
    assert {
        OptionalityType.FINANCIAL_EXERCISE,
        OptionalityType.CANCELLATION_OPTIONALITY,
        OptionalityType.EXTENSION_OPTIONALITY,
    } <= set(get_optionality_types(opt_inst))
    fin_req = next(r for r in get_exercise_requirements(opt_inst) if r.optionality_type is OptionalityType.FINANCIAL_EXERCISE)
    assert fin_req.allow_partial is True

    # 3. Gas storage automatically exposes STORAGE_OPTIONALITY (inject / withdraw)
    storage = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:STORAGE:TTF:2027"),
        instrument_type=InstrumentType.STORAGE,
        specification_reference=SpecificationReference("SPEC.STORAGE", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="gas_storage",
        terms=InstrumentTerms(currency="EUR"),
    )
    assert get_optionality_types(storage) == (OptionalityType.STORAGE_OPTIONALITY,)
    assert set(get_eligible_actions(storage)) == {"inject", "withdraw"}
    assert has_quantity_optionality(storage) is True
    assert has_delivery_optionality(storage) is True

    # 4. Validation catches invalid settlement optionality (<2 choices), invalid multiple exercise count, and unknown types
    bad_opts = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:BAD:OPT"),
        instrument_type=InstrumentType.STRUCTURED,
        specification_reference=SpecificationReference("SPEC.BAD", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="bad_opt",
        terms=InstrumentTerms(
            currency="USD",
            optionalities=(
                InstrumentOptionality(
                    optionality_id="BAD_SETTLE",
                    optionality_type=OptionalityType.SETTLEMENT_OPTIONALITY,
                    settlement_options=("cash",),  # Only 1 choice!
                ),
                InstrumentOptionality(
                    optionality_id="BAD_MULTI",
                    optionality_type=OptionalityType.MULTIPLE_EXERCISE_RIGHTS,
                    parameters={"max_exercises": 1},  # Must be >= 2
                ),
                InstrumentOptionality(
                    optionality_id="BAD_UNKNOWN",
                    optionality_type="mystery_right",
                ),
                InstrumentOptionality(
                    optionality_id="WARN_NO_HOLDER",
                    optionality_type=OptionalityType.FINANCIAL_EXERCISE,
                    exercise_rule_reference="RULE.EX.1",
                ),
            ),
        ),
    )
    val = validate_optionality(bad_opts)
    assert not val.is_valid
    codes = {i.code for i in val.issues}
    assert {
        "SETTLEMENT_OPTIONALITY_TOO_FEW_CHOICES",
        "INVALID_MULTIPLE_EXERCISE_COUNT",
        "UNKNOWN_OPTIONALITY_TYPE",
        "OPTIONALITY_MISSING_HOLDER",
    } <= codes
    assert any(i.code == "OPTIONALITY_MISSING_HOLDER" and i.severity is ValidationSeverity.WARNING for i in val.issues)
