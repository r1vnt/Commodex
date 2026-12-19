"""Tests for commodex.instruments.base.classification (Sections 6.1 - 6.3)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import json
from typing import ClassVar

from commodex.instruments.base.base import BaseInstrument, CustomInstrument
from commodex.instruments.base.classification import (
    DomainClassification,
    InstrumentClassification,
    ObservationStructure,
    TemporalStructure,
    classify_instrument,
    get_classification,
    has_currency_exposure,
    has_delivery_exposure,
    has_quantity_optionality,
    is_contingent,
    is_derivative,
    is_financial,
    is_linear,
    is_multi_leg,
    is_non_linear,
    is_path_dependent,
    is_physical,
    matches_classification,
    validate_classification,
)
from commodex.instruments.base.enums import (
    ClearingType,
    CommoditySector,
    ContractStructure,
    EconomicStructure,
    InstrumentCapability,
    InstrumentType,
    MarketType,
    QuantityType,
    UnderlyingType,
)
from commodex.instruments.base.types import (
    CashFlowReference,
    InstrumentLeg,
    InstrumentNotional,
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


@dataclass(frozen=True, kw_only=True)
class _MisleadingClassNameFuture(BaseInstrument):
    """Class name says 'Future', but explicit attributes define a physical gas swing option."""

    instrument_class_name: ClassVar[str] = "test_misleading_name"


def test_section_6_attribute_driven_classification_not_class_name() -> None:
    # Even though class name says "Future", explicit attributes drive every classification dimension
    inst = _MisleadingClassNameFuture(
        instrument_id="COMMODEX:INST:GAS_SWING:2027Q1",
        instrument_type=InstrumentType.OPTION,
        specification_reference=SpecificationReference("SPEC.GAS.SWING", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        terms=InstrumentTerms(
            effective_date=date(2027, 1, 1),
            maturity_date=date(2027, 3, 31),
            currency="EUR",
            quantity_definition=InstrumentQuantity(
                quantity=Decimal("100000"),
                unit="MWh",
                basis="daily_flow",
                commodity_id="NATURAL_GAS",
            ),
            settlement_definition=SettlementDefinition(
                settlement_method="physical",
                settlement_currency="USD",
                delivery_mechanism="pipeline_delivery",
            ),
            observation_requirements=(
                ObservationRequirement(
                    requirement_id="OBS.TTF.DAILY",
                    observation_type="daily_average_fixing",
                    reference_id="BENCH.TTF",
                    currency="EUR",
                ),
            ),
            payoff_requirements=(
                PayoffRequirement(
                    payoff_type="asian_swing_option",
                    is_linear=False,
                    required_inputs=("daily_price", "nominated_qty"),
                ),
            ),
            optionalities=(
                InstrumentOptionality(
                    optionality_id="OPT.SWING",
                    optionality_type="quantity_swing",
                    exercise_style="american",
                ),
            ),
            parameters={
                "commodity_sector": CommoditySector.ENERGY,
                "commodity_group": "gas",
                "market_type": MarketType.OTC,
            },
        ),
        underlying_references=(
            UnderlyingReference(
                reference_id="UND.TTF",
                underlying_type=UnderlyingType.BENCHMARK,
                commodity_id="NATURAL_GAS",
                currency="EUR",
            ),
        ),
        capabilities=frozenset({InstrumentCapability.DERIVATIVE, InstrumentCapability.PHYSICAL, InstrumentCapability.NON_LINEAR}),
    )

    cls = classify_instrument(inst)
    assert cls.instrument_type is InstrumentType.OPTION
    assert cls.commodity_sector is CommoditySector.ENERGY
    assert cls.commodity_group == "gas"
    assert str(cls.commodity_id) == "NATURAL_GAS"
    assert cls.market_type is MarketType.OTC
    assert cls.clearing_type is ClearingType.BILATERAL
    assert cls.economic_structure is EconomicStructure.PATH_DEPENDENT
    assert cls.observation_structure is ObservationStructure.PATH_DEPENDENT
    assert cls.quantity_type is QuantityType.RATE_BASED
    assert cls.settlement_method == "physical"

    # All Section 6.3 predicates
    assert is_derivative(inst) is True
    assert is_physical(inst) is True
    assert is_non_linear(inst) is True
    assert is_linear(inst) is False
    assert is_path_dependent(inst) is True
    assert is_contingent(inst) is True
    assert has_delivery_exposure(inst) is True
    assert has_currency_exposure(inst) is True  # EUR terms/underlying vs USD settlement
    assert has_quantity_optionality(inst) is True
    assert is_multi_leg(inst) is False

    # Round-trip & validation
    rt = InstrumentClassification.from_dict(json.loads(json.dumps(cls.to_dict())))
    assert rt == cls
    assert validate_classification(cls, instrument=inst).is_valid is True


def test_section_6_2_and_6_3_domains_matching_and_validation() -> None:
    # Multi-leg financial cash-settled swap
    swap = CustomInstrument(
        instrument_id="COMMODEX:CTR:OIL_SWAP:001",
        instrument_type=InstrumentType.SWAP,
        specification_reference=SpecificationReference("SPEC.OIL.SWAP", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="oil_swap",
        terms=InstrumentTerms(
            currency="USD",
            notional_definition=InstrumentNotional(amount=Decimal("800000"), currency="USD"),
            settlement_definition=SettlementDefinition(settlement_method="cash", settlement_currency="USD"),
            legs=(
                InstrumentLeg(leg_id="L.FIX", role="fixed", direction="pay", currency="USD"),
                InstrumentLeg(leg_id="L.FLT", role="floating", direction="receive", currency="USD"),
            ),
            cashflow_requirements=(CashFlowReference(cashflow_id="CF.1", currency="USD"),),
            parameters={"commodity_sector": CommoditySector.ENERGY, "market_type": MarketType.OTC},
        ),
        underlying_references=(
            UnderlyingReference(reference_id="UND.BRENT", underlying_type=UnderlyingType.BENCHMARK, commodity_id="CRUDE_OIL", currency="USD"),
        ),
        capabilities=frozenset({InstrumentCapability.FINANCIAL, InstrumentCapability.DERIVATIVE, InstrumentCapability.LINEAR, InstrumentCapability.MULTI_LEG}),
    )

    swap_cls = get_classification(swap)
    assert swap_cls.domain is DomainClassification.FINANCIAL
    assert swap_cls.contract_structure is ContractStructure.MULTI_LEG
    assert swap_cls.temporal_structure is TemporalStructure.RECURRING
    assert is_financial(swap) is True
    assert is_physical(swap) is False
    assert is_linear(swap) is True
    assert is_multi_leg(swap) is True
    assert has_delivery_exposure(swap) is False
    assert has_currency_exposure(swap) is False
    assert has_currency_exposure(swap, base_currency="EUR") is True

    # Storage infrastructure service instrument
    storage = CustomInstrument(
        instrument_id="COMMODEX:CTR:STORAGE:001",
        instrument_type=InstrumentType.STORAGE,
        specification_reference=SpecificationReference("SPEC.STORAGE", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="gas_storage",
        terms=InstrumentTerms(currency="EUR"),
        capabilities=frozenset({InstrumentCapability.SERVICE}),
    )
    assert classify_instrument(storage).domain is DomainClassification.INFRASTRUCTURE

    # Entitlement instrument
    eua = CustomInstrument(
        instrument_id="COMMODEX:INST:EUA:2027",
        instrument_type=InstrumentType.ENTITLEMENT,
        specification_reference=SpecificationReference("SPEC.EUA", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="carbon_allowance",
        terms=InstrumentTerms(
            currency="EUR",
            settlement_definition=SettlementDefinition(
                settlement_method="physical",
                delivery_mechanism="registry_transfer",
            ),
        ),
        capabilities=frozenset({InstrumentCapability.ENTITLEMENT}),
    )
    assert classify_instrument(eua).domain is DomainClassification.ENTITLEMENT

    # matches_classification supports pattern object, mapping, sets, and keyword filters
    assert matches_classification(swap, instrument_type=InstrumentType.SWAP, commodity_sector=CommoditySector.ENERGY) is True
    assert matches_classification(swap, instrument_type={InstrumentType.SWAP, InstrumentType.FORWARD}) is True
    assert matches_classification(swap, settlement_method="physical") is False
    pattern = InstrumentClassification(instrument_type=InstrumentType.SWAP, commodity_sector=CommoditySector.ENERGY)
    assert matches_classification(swap, pattern) is True

    # validate_classification catches incoherent classifications
    bad_cls = InstrumentClassification(
        instrument_type=InstrumentType.OPTION,
        economic_structure=EconomicStructure.LINEAR,
        settlement_method="physical",
        has_delivery_exposure=False,
    )
    val = validate_classification(bad_cls, instrument=swap)
    assert val.is_valid is False
    codes = {i.code for i in val.errors}
    assert {"CLS_OPTION_LINEAR", "CLS_PHYSICAL_WITHOUT_DELIVERY", "CLS_TYPE_MISMATCH"} <= codes
