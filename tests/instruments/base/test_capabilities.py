"""Tests for commodex.instruments.base.capabilities (Sections 7.1 & 7.2)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from commodex.instruments.base.base import CustomInstrument
from commodex.instruments.base.capabilities import (
    CAPABILITY_CATALOGUE,
    CAPABILITY_DESCRIPTIONS,
    InstrumentCapabilities,
    InstrumentCapability,
    combine_capabilities,
    derive_capabilities,
    get_capabilities,
    has_all_capabilities,
    has_any_capability,
    has_capability,
    require_capability,
    validate_capabilities,
)
from commodex.instruments.base.enums import InstrumentType, UnderlyingType
from commodex.instruments.base.types import (
    CashFlowReference,
    InstrumentLeg,
    InstrumentOptionality,
    InstrumentQuantity,
    InstrumentTerms,
    InstrumentVersion,
    ObservationRequirement,
    PayoffRequirement,
    SettlementDefinition,
    SpecificationReference,
    UnderlyingReference,
)


def test_section_7_1_all_twenty_seven_catalogue_capabilities_present() -> None:
    expected = {
        "has_underlying",
        "has_expiry",
        "has_maturity",
        "has_delivery_period",
        "has_fixed_quantity",
        "has_variable_quantity",
        "has_multiple_legs",
        "has_premium",
        "has_strike",
        "has_fixings",
        "has_cashflows",
        "has_physical_obligations",
        "cash_settleable",
        "physically_settleable",
        "exercisable",
        "assignable",
        "partially_exercisable",
        "path_dependent",
        "provisionally_priced",
        "amendable",
        "callable",
        "extendible",
        "transferable",
        "nettable",
        "rollable",
        "rebalanceable",
        "margined",
    }
    assert len(CAPABILITY_CATALOGUE) == 27
    assert {c.value for c in CAPABILITY_CATALOGUE} == expected
    assert set(CAPABILITY_DESCRIPTIONS.keys()) == CAPABILITY_CATALOGUE


def test_section_7_2_capability_matrix_and_query_functions() -> None:
    # 1. Future: underlying, expiry, fixed qty, cash settleable, margined, rollable
    fut = CustomInstrument(
        instrument_id="COMMODEX:INST:WTI:2027Z",
        instrument_type=InstrumentType.FUTURE,
        specification_reference=SpecificationReference("SPEC.WTI", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="crude_future",
        terms=InstrumentTerms(
            maturity_date=date(2027, 12, 20),
            quantity_definition=InstrumentQuantity(quantity=Decimal("1000"), unit="bbl"),
            settlement_definition=SettlementDefinition(settlement_method="cash", settlement_currency="USD"),
        ),
        underlying_references=(
            UnderlyingReference(reference_id="UND.WTI", underlying_type=UnderlyingType.COMMODITY, commodity_id="CRUDE_OIL"),
        ),
    )
    fut_caps = derive_capabilities(fut)
    assert has_all_capabilities(
        fut,
        (
            InstrumentCapability.HAS_UNDERLYING,
            InstrumentCapability.HAS_EXPIRY,
            InstrumentCapability.HAS_MATURITY,
            InstrumentCapability.HAS_FIXED_QUANTITY,
            InstrumentCapability.CASH_SETTLEABLE,
            InstrumentCapability.MARGINED,
            InstrumentCapability.ROLLABLE,
        ),
    )
    assert not has_capability(fut, InstrumentCapability.EXERCISABLE)
    assert not has_capability(fut, InstrumentCapability.PHYSICALLY_SETTLEABLE)

    # 2. Swap: underlying, maturity, multiple legs, fixings, cashflows, cash settleable, amendable, nettable
    swap = CustomInstrument(
        instrument_id="COMMODEX:CTR:SWAP:001",
        instrument_type=InstrumentType.SWAP,
        specification_reference=SpecificationReference("SPEC.SWAP", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="monthly_swap",
        terms=InstrumentTerms(
            maturity_date=date(2027, 12, 31),
            settlement_definition=SettlementDefinition(settlement_method="net_cash", settlement_currency="USD"),
            observation_requirements=(
                ObservationRequirement(requirement_id="O1", observation_type="benchmark_fixing", reference_id="BENCH.1"),
            ),
            cashflow_requirements=(CashFlowReference(cashflow_id="CF1", currency="USD"),),
            legs=(
                InstrumentLeg(leg_id="L1", role="fixed", direction="pay"),
                InstrumentLeg(leg_id="L2", role="floating", direction="receive"),
            ),
            parameters={"amendable": True},
        ),
        underlying_references=(UnderlyingReference(reference_id="UND.B1", underlying_type=UnderlyingType.BENCHMARK),),
    )
    assert has_all_capabilities(
        swap,
        (
            InstrumentCapability.HAS_UNDERLYING,
            InstrumentCapability.HAS_MULTIPLE_LEGS,
            InstrumentCapability.HAS_FIXINGS,
            InstrumentCapability.HAS_CASHFLOWS,
            InstrumentCapability.CASH_SETTLEABLE,
            InstrumentCapability.NETTABLE,
            InstrumentCapability.AMENDABLE,
        ),
    )

    # 3. American Asian Option: exercisable (structurally, independent of lifecycle state), assignable, partially exercisable, strike, premium, path dependent
    opt = CustomInstrument(
        instrument_id="COMMODEX:INST:APO:2027Z",
        instrument_type=InstrumentType.OPTION,
        specification_reference=SpecificationReference("SPEC.APO", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="american_asian_option",
        terms=InstrumentTerms(
            maturity_date=date(2027, 12, 15),
            settlement_definition=SettlementDefinition(settlement_method="cash", settlement_currency="USD"),
            payoff_requirements=(
                PayoffRequirement(
                    payoff_type="asian_call",
                    is_linear=False,
                    required_inputs=("average_price", "strike"),
                    parameters={"strike_price": Decimal("80")},
                ),
            ),
            optionalities=(
                InstrumentOptionality(
                    optionality_id="OPT.EX",
                    optionality_type="option_exercise",
                    exercise_style="american",
                    parameters={"partial_exercise": True},
                ),
            ),
            parameters={"provisional_pricing": True},
        ),
        underlying_references=(UnderlyingReference(reference_id="UND.WTI"),),
    )
    assert has_all_capabilities(
        opt,
        (
            InstrumentCapability.EXERCISABLE,
            InstrumentCapability.ASSIGNABLE,
            InstrumentCapability.PARTIALLY_EXERCISABLE,
            InstrumentCapability.HAS_STRIKE,
            InstrumentCapability.HAS_PREMIUM,
            InstrumentCapability.PATH_DEPENDENT,
            InstrumentCapability.PROVISIONALLY_PRICED,
        ),
    )
    assert has_any_capability(opt, (InstrumentCapability.CALLABLE, InstrumentCapability.EXERCISABLE)) is True
    require_capability(opt, InstrumentCapability.EXERCISABLE)
    with pytest.raises(ValueError, match="does not support required capability"):
        require_capability(opt, InstrumentCapability.REBALANCEABLE)

    # 4. Storage: delivery period, physical obligations, variable quantity, extendible, callable
    storage = CustomInstrument(
        instrument_id="COMMODEX:CTR:STOR:001",
        instrument_type=InstrumentType.STORAGE,
        specification_reference=SpecificationReference("SPEC.STOR", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="gas_storage",
        terms=InstrumentTerms(
            maturity_date=date(2028, 3, 31),
            settlement_definition=SettlementDefinition(settlement_method="physical", delivery_mechanism="pipeline_delivery"),
            optionalities=(
                InstrumentOptionality(optionality_id="O.SW", optionality_type="quantity_swing"),
                InstrumentOptionality(optionality_id="O.EXT", optionality_type="contract_extension"),
                InstrumentOptionality(optionality_id="O.CALL", optionality_type="early_termination_call"),
            ),
        ),
    )
    assert has_all_capabilities(
        storage,
        (
            InstrumentCapability.HAS_DELIVERY_PERIOD,
            InstrumentCapability.HAS_PHYSICAL_OBLIGATIONS,
            InstrumentCapability.PHYSICALLY_SETTLEABLE,
            InstrumentCapability.HAS_VARIABLE_QUANTITY,
            InstrumentCapability.EXTENDIBLE,
            InstrumentCapability.CALLABLE,
        ),
    )
    assert not has_capability(storage, InstrumentCapability.MARGINED)

    # combine_capabilities: union vs intersection
    union_caps = combine_capabilities(fut, storage, mode="union")
    inter_caps = combine_capabilities(fut, swap, mode="intersection")
    assert InstrumentCapability.ROLLABLE in union_caps and InstrumentCapability.EXTENDIBLE in union_caps
    assert InstrumentCapability.HAS_UNDERLYING in inter_caps
    assert InstrumentCapability.CASH_SETTLEABLE in inter_caps
    assert InstrumentCapability.ROLLABLE not in inter_caps

    # validate_capabilities passes for all four derived capability sets
    for inst in (fut, swap, opt, storage):
        assert validate_capabilities(get_capabilities(inst), instrument=inst).is_valid is True


def test_section_7_2_validate_capabilities_detects_structural_contradictions() -> None:
    bad_caps = InstrumentCapabilities(
        frozenset(
            {
                InstrumentCapability.PARTIALLY_EXERCISABLE,
                InstrumentCapability.SINGLE_LEG,
                InstrumentCapability.HAS_MULTIPLE_LEGS,
            }
        )
    )
    res = validate_capabilities(bad_caps)
    assert res.is_valid is False
    codes = {i.code for i in res.errors}
    assert {"CAP_PARTIAL_WITHOUT_EXERCISABLE", "CAP_SINGLE_AND_MULTI_LEG"} <= codes

    bad_qty = InstrumentCapabilities(
        frozenset({InstrumentCapability.HAS_FIXED_QUANTITY, InstrumentCapability.HAS_VARIABLE_QUANTITY})
    )
    assert validate_capabilities(bad_qty).is_valid is False

    # Physically settleable declared on cash-only instrument fails instrument consistency check
    cash_only = CustomInstrument(
        instrument_id="COMMODEX:INST:CASH:1",
        instrument_type=InstrumentType.FORWARD,
        specification_reference=SpecificationReference("SPEC.C", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="cash_fwd",
        terms=InstrumentTerms(settlement_definition=SettlementDefinition(settlement_method="cash", settlement_currency="USD")),
    )
    mismatch = validate_capabilities({InstrumentCapability.PHYSICALLY_SETTLEABLE}, instrument=cash_only)
    assert mismatch.is_valid is False
    assert mismatch.errors[0].code == "CAP_PHYSICAL_ON_CASH_ONLY"
