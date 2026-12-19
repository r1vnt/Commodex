"""Tests for commodex.instruments.base.settlement (Sections 21.1-21.2)."""

from __future__ import annotations

from decimal import Decimal

from commodex.core.conventions.settlement import enums as core_settle_enums
from commodex.core.conventions.settlement import types as core_settle_types
from commodex.core.conventions.types import ConventionReference
from commodex.instruments.base.base import CustomInstrument
from commodex.instruments.base.enums import (
    DependencyType,
    InstrumentCapability,
    InstrumentType,
    UnderlyingType,
)
from commodex.instruments.base.quantity import FixedQuantity
from commodex.instruments.base.settlement import (
    SettlementEvent,
    SettlementMethod,
    SettlementOutcome,
    SettlementReference,
    get_daily_settlement_requirements,
    get_final_settlement_requirements,
    get_settlement_currency,
    get_settlement_dependencies,
    get_settlement_method,
    get_settlement_quantity_basis,
    get_settlement_reference,
    get_supported_settlement_outcomes,
    validate_settlement_compatibility,
)
from commodex.instruments.base.types import (
    CalendarReference,
    InstrumentTerms,
    InstrumentVersion,
    SettlementDefinition,
    UnderlyingReference,
)
from commodex.instruments.specifications.identifiers import CommodityId, InstrumentId
from commodex.instruments.specifications.types import SpecificationReference


def test_section_21_1_all_ten_outcomes_and_core_settlement_reuse() -> None:
    assert SettlementMethod is core_settle_enums.SettlementMethod
    assert SettlementEvent is core_settle_enums.SettlementEvent
    assert SettlementReference is core_settle_types.SettlementReference

    assert {o.value for o in SettlementOutcome} == {
        "cash_payment",
        "physical_delivery",
        "entitlement_transfer",
        "futures_position_creation",
        "forward_creation",
        "swap_creation",
        "multiple_obligations",
        "conditional_outcome",
        "provisional_settlement",
        "no_further_obligation",
    }

    # 1. Futures -> daily variation required + cash final settlement
    brent_fut = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:BRENT:FUT:2027Z"),
        instrument_type=InstrumentType.FUTURE,
        specification_reference=SpecificationReference("SPEC.BRENT.FUT", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="brent_future",
        terms=InstrumentTerms(
            currency="USD",
            quantity=FixedQuantity(quantity_per_lot=Decimal("1000"), unit="bbl"),
            settlement_definition=SettlementDefinition(
                settlement_method="cash",
                settlement_currency="USD",
                convention_reference=ConventionReference("CONV.ICE.BRENT.SETTLE", version="2.0.0"),
            ),
            calendar_references=(CalendarReference(calendar_id="CAL.ICE.SETTLE", role="settlement"),),
        ),
    )
    assert get_settlement_method(brent_fut) is SettlementMethod.CASH
    sref = get_settlement_reference(brent_fut)
    assert sref is not None and str(sref.convention_id) == "CONV.ICE.BRENT.SETTLE"
    daily = get_daily_settlement_requirements(brent_fut)
    assert daily.required is True
    assert daily.event is SettlementEvent.DAILY_VARIATION
    final = get_final_settlement_requirements(brent_fut)
    assert final.method is SettlementMethod.CASH
    assert final.requires_prior_variation_reference is True
    assert SettlementOutcome.CASH_PAYMENT in final.supported_outcomes
    assert validate_settlement_compatibility(brent_fut).is_valid

    # 2. Concentrates physical contract with provisional settlement -> PHYSICAL_DELIVERY + CASH_PAYMENT + PROVISIONAL_SETTLEMENT
    conc = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:CU:CONC:2027"),
        instrument_type=InstrumentType.PHYSICAL,
        specification_reference=SpecificationReference("SPEC.CU.CONC", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="copper_concentrate_supply",
        capabilities=frozenset({InstrumentCapability.PHYSICALLY_SETTLEABLE, InstrumentCapability.PROVISIONALLY_PRICED}),
        terms=InstrumentTerms(
            currency="USD",
            quantity=FixedQuantity(quantity_per_lot=Decimal("10000"), unit="t"),
            settlement_definition=SettlementDefinition(
                settlement_method="physical",
                settlement_currency="USD",
                delivery_mechanism="vessel_loading",
                parameters={"allow_provisional": True},
            ),
            parameters={"delivery_location": "LOC.ANTOFAGASTA", "quality_reference": "GRADE.CU_CONC_28"},
        ),
    )
    assert get_daily_settlement_requirements(conc).required is False
    conc_final = get_final_settlement_requirements(conc)
    assert conc_final.allow_provisional is True
    assert {
        SettlementOutcome.PHYSICAL_DELIVERY,
        SettlementOutcome.CASH_PAYMENT,
        SettlementOutcome.PROVISIONAL_SETTLEMENT,
    } <= set(conc_final.supported_outcomes)
    qbasis = get_settlement_quantity_basis(conc)
    assert qbasis.unit == "t"
    assert qbasis.dimension == "mass"
    assert qbasis.is_provisional_capable is True

    # 3. Entitlement -> ENTITLEMENT_TRANSFER
    eua = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:EUA:2027"),
        instrument_type=InstrumentType.ENTITLEMENT,
        specification_reference=SpecificationReference("SPEC.EUA", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="carbon_allowance",
        terms=InstrumentTerms(currency="EUR", quantity=FixedQuantity(quantity_per_lot=Decimal("1000"), unit="t")),
    )
    assert SettlementOutcome.ENTITLEMENT_TRANSFER in get_supported_settlement_outcomes(eua)

    # 4-6. Options exercising into futures / forward / swap + NO_FURTHER_OBLIGATION on lapse
    for ex_outcome, expected_enum in (
        ("futures", SettlementOutcome.FUTURES_POSITION_CREATION),
        ("forward", SettlementOutcome.FORWARD_CREATION),
        ("swap", SettlementOutcome.SWAP_CREATION),
    ):
        opt = CustomInstrument(
            instrument_id=InstrumentId(f"COMMODEX:INST:OPT:{ex_outcome.upper()}"),
            instrument_type=InstrumentType.OPTION,
            specification_reference=SpecificationReference("SPEC.OPT", "1.0.0"),
            version=InstrumentVersion("1.0.0"),
            custom_type_name=f"{ex_outcome}_option",
            underlying_references=(
                UnderlyingReference(
                    reference_id=f"UND.{ex_outcome.upper()}",
                    underlying_type=UnderlyingType.FUTURE,
                    instrument_id=InstrumentId(f"COMMODEX:INST:UND:{ex_outcome.upper()}"),
                ),
            ),
            terms=InstrumentTerms(currency="USD", parameters={"exercise_outcome": ex_outcome}),
        )
        outs = get_supported_settlement_outcomes(opt)
        assert expected_enum in outs
        assert SettlementOutcome.NO_FURTHER_OBLIGATION in outs
        assert validate_settlement_compatibility(opt).is_valid

    # 7-8. Hybrid -> MULTIPLE_OBLIGATIONS; Optional -> CONDITIONAL_OUTCOME
    hyb = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:HYB:1"),
        instrument_type=InstrumentType.HYBRID,
        specification_reference=SpecificationReference("SPEC.HYB", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="hybrid",
        terms=InstrumentTerms(
            currency="USD",
            quantity=FixedQuantity(quantity_per_lot=Decimal("500"), unit="bbl"),
            settlement_definition=SettlementDefinition(settlement_method="hybrid"),
        ),
    )
    assert SettlementOutcome.MULTIPLE_OBLIGATIONS in get_supported_settlement_outcomes(hyb)

    opt_settle = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:OPT_SETTLE:1"),
        instrument_type=InstrumentType.FORWARD,
        specification_reference=SpecificationReference("SPEC.FWD", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="optional_settlement_fwd",
        terms=InstrumentTerms(
            currency="USD",
            quantity=FixedQuantity(quantity_per_lot=Decimal("500"), unit="bbl"),
            settlement_definition=SettlementDefinition(settlement_method="optional"),
        ),
    )
    assert SettlementOutcome.CONDITIONAL_OUTCOME in get_supported_settlement_outcomes(opt_settle)


def test_section_21_2_currency_dependencies_and_compatibility_validation() -> None:
    # Cross-currency contract (USD contract settling in EUR) with explicit FX reference passes
    cross_ok = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:SWAP:CROSS:OK"),
        instrument_type=InstrumentType.SWAP,
        specification_reference=SpecificationReference("SPEC.SWAP", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="quanto_swap",
        terms=InstrumentTerms(
            currency="USD",
            settlement_definition=SettlementDefinition(
                settlement_method="cash",
                settlement_currency="EUR",
                convention_reference=ConventionReference("CONV.SETTLE.CROSS"),
            ),
            calendar_references=(CalendarReference(calendar_id="CAL.TARGET2", role="settlement"),),
            parameters={"fx_reference": "FX.EURUSD.ECB"},
        ),
    )
    assert get_settlement_currency(cross_ok) == "EUR"
    assert validate_settlement_compatibility(cross_ok).is_valid
    deps = get_settlement_dependencies(cross_ok)
    assert {DependencyType(d.dependency_type) for d in deps} == {
        DependencyType.CONVENTION,
        DependencyType.CALENDAR,
        DependencyType.FX,
    }

    # Cross-currency WITHOUT FX reference fails validation
    cross_bad = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:SWAP:CROSS:BAD"),
        instrument_type=InstrumentType.SWAP,
        specification_reference=SpecificationReference("SPEC.SWAP", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="cross_no_fx",
        terms=InstrumentTerms(
            currency="USD",
            settlement_definition=SettlementDefinition(settlement_method="cash", settlement_currency="EUR"),
        ),
    )
    res_cross = validate_settlement_compatibility(cross_bad)
    assert not res_cross.is_valid
    assert any(i.code == "CROSS_CURRENCY_SETTLEMENT_MISSING_FX" for i in res_cross.issues)

    # Cash-settled instrument declaring physical delivery mechanism + incompatible capabilities fails
    contradiction = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:BAD:SETTLE"),
        instrument_type=InstrumentType.SWAP,
        specification_reference=SpecificationReference("SPEC.SWAP", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="bad_settle",
        capabilities=frozenset({InstrumentCapability.PHYSICALLY_SETTLEABLE}),
        terms=InstrumentTerms(
            settlement_definition=SettlementDefinition(
                settlement_method="cash",
                delivery_mechanism="pipeline_delivery",
            )
        ),
    )
    res_bad = validate_settlement_compatibility(contradiction)
    assert not res_bad.is_valid
    codes = {i.code for i in res_bad.issues}
    assert {
        "SETTLEMENT_MISSING_CURRENCY",
        "CASH_SETTLEMENT_WITH_DELIVERY_MECHANISM",
        "SETTLEMENT_CAPABILITY_MISMATCH",
    } <= codes
