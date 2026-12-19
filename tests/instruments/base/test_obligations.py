"""Tests for commodex.instruments.base.obligations (Sections 20.1-20.2)."""

from __future__ import annotations

from decimal import Decimal

from commodex.core.conventions.settlement import final as core_final
from commodex.core.conventions.settlement import physical as core_phys
from commodex.core.conventions.settlement import types as core_settle
from commodex.core.conventions.types import ConventionReference
from commodex.instruments.base.base import CustomInstrument
from commodex.instruments.base.enums import (
    DependencyType,
    InstrumentCapability,
    InstrumentType,
    UnderlyingType,
)
from commodex.instruments.base.obligations import (
    CashObligation,
    ContractualObligationCategory,
    DocumentaryRequirement,
    FinalObligationKind,
    LinkedObligation,
    ObligationRequirement,
    ObligationState,
    ObligationStatus,
    PhysicalObligation,
    RequiredObligationSpec,
    get_cash_obligation_requirements,
    get_contingent_obligations,
    get_obligation_dependencies,
    get_obligation_requirements,
    get_physical_obligation_requirements,
    validate_obligation_requirements,
)
from commodex.instruments.base.quantity import FixedQuantity
from commodex.instruments.base.types import (
    CalendarReference,
    InstrumentTerms,
    InstrumentVersion,
    SettlementDefinition,
    UnderlyingReference,
)
from commodex.instruments.lifecycle.obligations import types as lc_obligations
from commodex.instruments.specifications.identifiers import CommodityId, InstrumentId
from commodex.instruments.specifications.types import SpecificationReference


def test_section_20_1_reuses_core_and_lifecycle_models_and_covers_all_ten_categories() -> None:
    # Verify exact class identity reuse — no competing cash/physical obligation models
    assert CashObligation is core_settle.CashObligation
    assert PhysicalObligation is core_settle.PhysicalObligation
    assert RequiredObligationSpec is core_final.RequiredObligationSpec
    assert DocumentaryRequirement is core_phys.DocumentaryRequirement
    assert LinkedObligation is lc_obligations.LinkedObligation
    assert ObligationStatus is lc_obligations.ObligationStatus
    assert ObligationState is lc_obligations.ObligationState

    # All 10 Section 20.1 categories present
    assert {c.value for c in ContractualObligationCategory} == {
        "monetary_payment",
        "physical_delivery",
        "premium",
        "entitlement_transfer",
        "position_creation",
        "capacity_provision",
        "storage_service",
        "documentary_performance",
        "financing_repayment",
        "contingent_obligation",
    }

    # 1. Commodity swap -> MONETARY_PAYMENT
    swap = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:SWAP:TTF"),
        instrument_type=InstrumentType.SWAP,
        specification_reference=SpecificationReference("SPEC.SWAP", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="swap",
        terms=InstrumentTerms(
            currency="EUR",
            settlement_definition=SettlementDefinition(settlement_method="cash"),
            convention_references=(ConventionReference("CONV.SETTLE.CASH"),),
            calendar_references=(CalendarReference(calendar_id="CAL.TARGET2"),),
        ),
    )
    swap_reqs = get_obligation_requirements(swap)
    assert [r.category for r in swap_reqs] == [ContractualObligationCategory.MONETARY_PAYMENT]
    assert swap_reqs[0].to_core_spec().kind is FinalObligationKind.CASH_PAYMENT
    assert validate_obligation_requirements(swap).is_valid

    # 2. Oil physical forward + documentary requirements -> PHYSICAL_DELIVERY + MONETARY_PAYMENT + DOCUMENTARY_PERFORMANCE
    oil_fwd = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:FWD:BRENT:CARGO"),
        instrument_type=InstrumentType.PHYSICAL,
        specification_reference=SpecificationReference("SPEC.CRUDE.CARGO", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="physical_oil_forward",
        underlying_references=(
            UnderlyingReference(
                reference_id="UND.BRENT",
                underlying_type=UnderlyingType.COMMODITY,
                commodity_id=CommodityId("CRUDE_OIL"),
                unit="bbl",
            ),
        ),
        terms=InstrumentTerms(
            currency="USD",
            quantity=FixedQuantity(quantity_per_lot=Decimal("600000"), unit="bbl"),
            settlement_definition=SettlementDefinition(settlement_method="physical", delivery_mechanism="vessel_loading"),
            parameters={
                "delivery_location": "LOC.HOUND_POINT",
                "documentary_requirements": ["bill_of_lading", "certificate_of_quality"],
            },
        ),
    )
    oil_reqs = get_obligation_requirements(oil_fwd)
    oil_cats = {r.category for r in oil_reqs}
    assert {
        ContractualObligationCategory.PHYSICAL_DELIVERY,
        ContractualObligationCategory.MONETARY_PAYMENT,
        ContractualObligationCategory.DOCUMENTARY_PERFORMANCE,
    } == oil_cats
    doc_req = next(r for r in oil_reqs if r.category is ContractualObligationCategory.DOCUMENTARY_PERFORMANCE)
    assert isinstance(doc_req.to_core_spec(), DocumentaryRequirement)
    assert validate_obligation_requirements(oil_fwd).is_valid

    # 3. Futures option -> PREMIUM (unconditional) + POSITION_CREATION (contingent)
    fut_opt = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:OPT:BRENT:Z27:C80"),
        instrument_type=InstrumentType.OPTION,
        specification_reference=SpecificationReference("SPEC.BRENT.OPT", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="futures_option",
        capabilities=frozenset({InstrumentCapability.EXERCISABLE, InstrumentCapability.HAS_PREMIUM}),
        underlying_references=(
            UnderlyingReference(
                reference_id="UND.BRENT.Z27",
                underlying_type=UnderlyingType.FUTURE,
                instrument_id=InstrumentId("COMMODEX:INST:FUT:BRENT:Z27"),
                unit="bbl",
            ),
        ),
        terms=InstrumentTerms(
            currency="USD",
            quantity=FixedQuantity(quantity_per_lot=Decimal("1000"), unit="bbl"),
            parameters={"exercise_outcome": "futures"},
        ),
    )
    opt_reqs = get_obligation_requirements(fut_opt)
    assert {r.category for r in opt_reqs} == {
        ContractualObligationCategory.PREMIUM,
        ContractualObligationCategory.POSITION_CREATION,
    }
    pos_req = next(r for r in opt_reqs if r.category is ContractualObligationCategory.POSITION_CREATION)
    assert pos_req.is_contingent is True
    assert pos_req.to_core_spec().kind is FinalObligationKind.FUTURES_POSITION_CREATION
    assert pos_req.to_core_spec().conditional is True
    assert validate_obligation_requirements(fut_opt).is_valid

    # 4-8. Entitlement, Capacity, Storage, Financing, Contingent Structured
    for itype, expected_cat in (
        (InstrumentType.ENTITLEMENT, ContractualObligationCategory.ENTITLEMENT_TRANSFER),
        (InstrumentType.CAPACITY, ContractualObligationCategory.CAPACITY_PROVISION),
        (InstrumentType.STORAGE, ContractualObligationCategory.STORAGE_SERVICE),
        (InstrumentType.FINANCING, ContractualObligationCategory.FINANCING_REPAYMENT),
        (InstrumentType.STRUCTURED, ContractualObligationCategory.CONTINGENT_OBLIGATION),
    ):
        inst = CustomInstrument(
            instrument_id=InstrumentId(f"COMMODEX:INST:{itype.value.upper()}:1"),
            instrument_type=itype,
            specification_reference=SpecificationReference(f"SPEC.{itype.value.upper()}", "1.0.0"),
            version=InstrumentVersion("1.0.0"),
            custom_type_name=itype.value,
            terms=InstrumentTerms(
                currency="EUR",
                quantity=FixedQuantity(quantity_per_lot=Decimal("100"), unit="MWh"),
            ),
        )
        reqs = get_obligation_requirements(inst)
        assert expected_cat in {r.category for r in reqs}
        assert validate_obligation_requirements(inst).is_valid


def test_section_20_2_filtering_dependencies_validation_and_roundtrip() -> None:
    fut_opt = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:OPT:CL:Z27"),
        instrument_type=InstrumentType.OPTION,
        specification_reference=SpecificationReference("SPEC.CL.OPT", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="futures_option",
        underlying_references=(
            UnderlyingReference(
                reference_id="UND.CL.Z27",
                underlying_type=UnderlyingType.FUTURE,
                instrument_id=InstrumentId("COMMODEX:INST:FUT:CL:Z27"),
                unit="bbl",
            ),
        ),
        terms=InstrumentTerms(
            currency="USD",
            calendar_references=(CalendarReference(calendar_id="CAL.NYMEX"),),
            convention_references=(ConventionReference("CONV.NYMEX.OPT"),),
            parameters={"exercise_outcome": "futures"},
        ),
    )

    cash_reqs = get_cash_obligation_requirements(fut_opt)
    assert len(cash_reqs) == 1
    assert cash_reqs[0].category is ContractualObligationCategory.PREMIUM

    contingent = get_contingent_obligations(fut_opt)
    assert len(contingent) == 1
    assert contingent[0].category is ContractualObligationCategory.POSITION_CREATION

    # Obligation dependencies surface settlement convention, calendar, and target underlying instrument
    deps = get_obligation_dependencies(fut_opt)
    dep_types = {DependencyType(d.dependency_type) for d in deps}
    assert {DependencyType.CONVENTION, DependencyType.CALENDAR, DependencyType.INSTRUMENT} <= dep_types

    # Round-trip serialisation
    rt = ObligationRequirement.from_dict(contingent[0].to_dict())
    assert rt == contingent[0]

    # Validation catches missing currency on cash obligation, missing unit on physical, and cash/physical contradiction
    cash_swap = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:SWAP:BAD"),
        instrument_type=InstrumentType.SWAP,
        specification_reference=SpecificationReference("SPEC.SWAP", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="swap",
        terms=InstrumentTerms(settlement_definition=SettlementDefinition(settlement_method="cash")),
    )
    bad_reqs = (
        ObligationRequirement(
            requirement_id="BAD:CASH",
            category=ContractualObligationCategory.MONETARY_PAYMENT,
            currency=None,
        ),
        ObligationRequirement(
            requirement_id="BAD:PHYS",
            category=ContractualObligationCategory.PHYSICAL_DELIVERY,
            unit=None,
        ),
        ObligationRequirement(
            requirement_id="BAD:POS",
            category=ContractualObligationCategory.POSITION_CREATION,
            is_contingent=True,
            core_spec=RequiredObligationSpec(
                kind=FinalObligationKind.FUTURES_POSITION_CREATION,
                role="pos",
                conditional=False,  # Mismatch with is_contingent=True!
            ),
        ),
    )
    val = validate_obligation_requirements(cash_swap, requirements=bad_reqs)
    assert not val.is_valid
    codes = {i.code for i in val.issues}
    assert {
        "CASH_OBLIGATION_MISSING_CURRENCY",
        "PHYSICAL_OBLIGATION_MISSING_UNIT",
        "PHYSICAL_OBLIGATION_ON_CASH_INSTRUMENT",
        "POSITION_CREATION_MISSING_UNDERLYING_INSTRUMENT",
        "CORE_SPEC_CONTINGENCY_MISMATCH",
    } <= codes

    # Physical filter excludes pure cash obligations
    phys_only = get_physical_obligation_requirements(cash_swap)
    assert phys_only == ()
