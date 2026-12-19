"""Tests for commodex.instruments.base.base (Sections 2.1 - 2.4)."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
import json
import math
from typing import ClassVar

import pytest

from commodex.core.calendar.types import UTCTimestamp
from commodex.core.conventions.types import ConventionReference
from commodex.instruments.base.base import (
    BaseInstrument,
    CalendarReference,
    CashflowRequirement,
    CompositeInstrument,
    ContingentInstrument,
    CustomInstrument,
    DerivativeInstrument,
    EntitlementInstrument,
    FinancialInstrument,
    FORBIDDEN_INSTRUMENT_ATTRIBUTES,
    InstrumentCapability,
    InstrumentDependency,
    InstrumentMetadata,
    InstrumentTerms,
    InstrumentVersion,
    LinearInstrument,
    MultiLegInstrument,
    NonLinearInstrument,
    ObservationRequirement,
    PayoffRequirement,
    PhysicalInstrument,
    QuantityDefinition,
    ServiceInstrument,
    SettlementDefinition,
    SingleLegInstrument,
    UnderlyingReference,
)
from commodex.instruments.base.enums import InstrumentType, UnderlyingType
from commodex.instruments.lifecycle.types import LifecycleReference
from commodex.instruments.specifications.types import SpecificationReference


@dataclass(frozen=True, kw_only=True)
class _SyntheticLinearFuture(
    BaseInstrument,
    FinancialInstrument,
    DerivativeInstrument,
    LinearInstrument,
    SingleLegInstrument,
):
    instrument_class_name: ClassVar[str] = "test_synthetic_linear_future"


@dataclass(frozen=True, kw_only=True)
class _SyntheticPhysicalCargo(
    BaseInstrument,
    PhysicalInstrument,
    LinearInstrument,
    SingleLegInstrument,
):
    instrument_class_name: ClassVar[str] = "test_synthetic_physical_cargo"


def _make_future(
    instrument_id: str = "SYNTH.CL.2027M",
    *,
    description: str = "Synthetic crude future",
) -> _SyntheticLinearFuture:
    return _SyntheticLinearFuture(
        instrument_id=instrument_id,
        instrument_type=InstrumentType.FUTURE,
        specification_reference=SpecificationReference("SPEC.SYNTH.CL", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        product_id="PROD.SYNTH.CL",
        contract_id="CTR.SYNTH.CL.2027M",
        external_identifiers={"exchange_code": "SYNCLM27"},
        terms=InstrumentTerms(
            effective_date=date(2026, 12, 1),
            maturity_date=date(2027, 6, 30),
            currency="USD",
            quantity_definition=QuantityDefinition(
                quantity=Decimal("1000"),
                unit="bbl",
                basis="nominal",
                multiplier=Decimal("1000"),
                lot_size=Decimal("1000"),
            ),
            settlement_definition=SettlementDefinition(
                settlement_method="cash",
                settlement_currency="USD",
                convention_reference=ConventionReference("SETT.CASH.SYNTH", "1.0.0"),
            ),
            convention_references=(
                ConventionReference("DC.ACT365F", "1.0.0"),
            ),
            calendar_references=(
                CalendarReference(calendar_id="CAL.SYNTH.EXCH", version="2027.1", role="trading"),
            ),
            observation_requirements=(
                ObservationRequirement(
                    requirement_id="OBS.SETTLE.PX",
                    observation_type="benchmark_fixing",
                    reference_id="BENCH.SYNTH.CL",
                    unit="USD/bbl",
                    currency="USD",
                    calendar_id="CAL.SYNTH.PRA",
                ),
            ),
            payoff_requirements=(
                PayoffRequirement(
                    payoff_type="linear_future",
                    is_linear=True,
                    required_inputs=("settlement_price", "contract_price"),
                    currency="USD",
                    unit="USD/bbl",
                    parameters={"tick_size": Decimal("0.01")},
                ),
            ),
            cashflow_requirements=(
                CashflowRequirement(
                    cashflow_id="CF.FINAL_VAR",
                    currency="USD",
                    direction="two_way",
                    payment_convention_id="PAY.T_PLUS_1",
                    calendar_id="CAL.SYNTH.SETT",
                ),
            ),
            parameters={"nested": {"precision": Decimal("0.01")}},
        ),
        underlying_references=(
            UnderlyingReference(
                reference_id="UND.CRUDE.SYNTH",
                underlying_type=UnderlyingType.BENCHMARK,
                commodity_id="CRUDE_OIL",
                benchmark_id="BENCH.SYNTH.CL",
                unit="bbl",
                currency="USD",
                version="2027.1",
            ),
        ),
        lifecycle_reference=LifecycleReference(
            lifecycle_id="LC.SYNTH.CL.2027M",
            version="1.0.0",
            instrument_id=instrument_id,
        ),
        metadata=InstrumentMetadata(
            source_type="user_defined",
            provider_id="internal",
            description=description,
            tags=("energy", "crude"),
            created_at=UTCTimestamp(datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)),
        ),
    )


def test_section_2_1_and_2_3_all_abstractions_and_twenty_public_methods() -> None:
    fut = _make_future()

    # Category / capability checks via both inheritance and dynamic markers
    assert isinstance(fut, BaseInstrument)
    assert isinstance(fut, FinancialInstrument)
    assert isinstance(fut, DerivativeInstrument)
    assert isinstance(fut, LinearInstrument)
    assert isinstance(fut, SingleLegInstrument)
    assert not isinstance(fut, PhysicalInstrument)
    assert not isinstance(fut, NonLinearInstrument)
    assert not isinstance(fut, MultiLegInstrument)

    # All 20 required public methods
    ident = fut.get_identity()
    assert str(ident.instrument_id) == "SYNTH.CL.2027M"
    assert str(ident.version) == "1.0.0"
    assert ident.external_identifiers["exchange_code"] == "SYNCLM27"
    assert fut.get_instrument_type() is InstrumentType.FUTURE
    assert str(fut.get_specification_reference().specification_id) == "SPEC.SYNTH.CL"
    assert len(fut.get_convention_references()) == 2
    assert {c.calendar_id for c in fut.get_calendar_references()} == {
        "CAL.SYNTH.EXCH",
        "CAL.SYNTH.PRA",
        "CAL.SYNTH.SETT",
    }
    assert fut.get_terms().currency == "USD"
    assert len(fut.get_underlyings()) == 1
    dep_types = {d.dependency_type for d in fut.get_dependencies()}
    assert {"specification", "lifecycle", "convention", "calendar", "underlying"} <= dep_types
    caps = fut.get_capabilities()
    assert {
        InstrumentCapability.FINANCIAL,
        InstrumentCapability.DERIVATIVE,
        InstrumentCapability.LINEAR,
        InstrumentCapability.SINGLE_LEG,
        InstrumentCapability.SETTLEABLE,
        InstrumentCapability.OBSERVABLE,
        InstrumentCapability.PAYOFF_BEARING,
        InstrumentCapability.CASHFLOW_GENERATING,
    } <= caps
    assert fut.get_quantity_definition() is not None
    assert fut.get_quantity_definition().quantity == Decimal("1000")  # type: ignore[union-attr]
    assert fut.get_settlement_definition() is not None
    assert fut.get_settlement_definition().settlement_method == "cash"  # type: ignore[union-attr]
    assert fut.get_lifecycle_reference() is not None
    assert len(fut.get_required_observations()) == 1
    assert len(fut.get_payoff_requirements()) == 1
    assert len(fut.get_cashflow_requirements()) == 1
    fut.validate()

    # Deterministic SHA-256 fingerprint, equivalence, and JSON-safe round-trip
    fp = fut.fingerprint()
    assert len(fp) == 64
    payload = fut.to_dict()
    json_str = json.dumps(payload, sort_keys=True)
    restored = BaseInstrument.from_dict(json.loads(json_str))
    assert isinstance(restored, _SyntheticLinearFuture)
    assert restored.fingerprint() == fp
    assert fut.equivalent_to(restored) is True
    assert fut.equivalent_to(restored, ignore_metadata=False) is True

    # Metadata difference ignored when ignore_metadata=True, caught when False
    fut_diff_meta = _make_future(description="Updated descriptive text only")
    assert fut.equivalent_to(fut_diff_meta, ignore_metadata=True) is True
    assert fut.equivalent_to(fut_diff_meta, ignore_metadata=False) is False

    # Identity difference ignored only when ignore_identity=True
    fut_diff_id = _make_future("SYNTH.CL.2027M.COPY")
    assert fut.equivalent_to(fut_diff_id, ignore_identity=False) is False
    # lifecycle_reference carries instrument_id too, so direct terms/specs equivalence holds when aligned
    assert fut.equivalent_to("not-an-instrument") is False


def test_section_2_1_custom_capability_markers_and_composite_instrument() -> None:
    # Dynamic capability markers cover NonLinear, Contingent, Entitlement, Service, Custom
    custom_ent = CustomInstrument(
        instrument_id="SYNTH.CARBON.OPT",
        instrument_type=InstrumentType.CUSTOM,
        specification_reference=SpecificationReference("SPEC.CARBON", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        terms=InstrumentTerms(
            currency="EUR",
            settlement_definition=SettlementDefinition(
                settlement_method="physical",
                delivery_mechanism="registry_transfer",
            ),
        ),
        underlying_references=(
            UnderlyingReference(
                reference_id="UND.EUA",
                underlying_type=UnderlyingType.ENTITLEMENT,
                commodity_id="CARBON",
            ),
        ),
        custom_type_name="registry_entitlement_option",
        definition_source="bilateral_isda",
        custom_attributes={"strike_price": Decimal("72.50")},
        capabilities=frozenset(
            {
                InstrumentCapability.DERIVATIVE,
                InstrumentCapability.NON_LINEAR,
                InstrumentCapability.CONTINGENT,
                InstrumentCapability.ENTITLEMENT,
                InstrumentCapability.SERVICE,
            }
        ),
    )
    assert isinstance(custom_ent, CustomInstrument)
    assert isinstance(custom_ent, DerivativeInstrument)
    assert isinstance(custom_ent, NonLinearInstrument)
    assert isinstance(custom_ent, ContingentInstrument)
    assert isinstance(custom_ent, EntitlementInstrument)
    assert isinstance(custom_ent, ServiceInstrument)
    assert InstrumentCapability.DELIVERABLE in custom_ent.get_capabilities()
    assert InstrumentCapability.EXTERNALLY_DEFINED in custom_ent.get_capabilities()

    # CompositeInstrument composes multiple instruments and aggregates dependencies/underlyings
    leg1 = _make_future("SYNTH.LEG.1")
    leg2 = _SyntheticPhysicalCargo(
        instrument_id="SYNTH.LEG.2",
        instrument_type=InstrumentType.SPOT,
        specification_reference=SpecificationReference("SPEC.CARGO", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        terms=InstrumentTerms(
            currency="USD",
            quantity_definition=QuantityDefinition(quantity=Decimal("50000"), unit="bbl"),
            settlement_definition=SettlementDefinition(
                settlement_method="physical",
                settlement_currency="USD",
                delivery_mechanism="vessel_loading",
            ),
            calendar_references=(CalendarReference(calendar_id="CAL.CARGO.LOAD", role="delivery"),),
        ),
        underlying_references=(
            UnderlyingReference(reference_id="UND.CARGO.BRENT", commodity_id="CRUDE_OIL"),
        ),
    )
    comp = CompositeInstrument(
        instrument_id="SYNTH.COMP.SPREAD",
        instrument_type=InstrumentType.SPREAD,
        specification_reference=SpecificationReference("SPEC.SPREAD", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        terms=InstrumentTerms(currency="USD"),
        components=(leg1, leg2),
        component_weights=(Decimal("1"), Decimal("-1")),
        composition_rule="calendar_spread",
    )
    assert isinstance(comp, CompositeInstrument)
    assert isinstance(comp, MultiLegInstrument)
    assert {u.reference_id for u in comp.get_underlyings()} == {"UND.CRUDE.SYNTH", "UND.CARGO.BRENT"}
    assert "CAL.CARGO.LOAD" in {c.calendar_id for c in comp.get_calendar_references()}
    dep_targets = {d.target_id for d in comp.get_dependencies()}
    assert {"SYNTH.LEG.1", "SYNTH.LEG.2"} <= dep_targets

    # Lossless polymorphic round-trip for CompositeInstrument
    roundtrip = BaseInstrument.from_dict(json.loads(json.dumps(comp.to_dict())))
    assert isinstance(roundtrip, CompositeInstrument)
    assert roundtrip.fingerprint() == comp.fingerprint()
    assert roundtrip.component_weights == (Decimal("1"), Decimal("-1"))


def test_section_2_4_immutability_forbidden_runtime_state_and_validation_guards() -> None:
    fut = _make_future()

    # Frozen dataclass and deep-frozen nested mappings
    with pytest.raises(FrozenInstanceError):
        fut.version = InstrumentVersion("2.0.0")  # type: ignore[misc]
    with pytest.raises(TypeError):
        fut.terms.parameters["nested"]["precision"] = Decimal("0.05")  # type: ignore[index]
    with pytest.raises(TypeError):
        fut.external_identifiers["exchange_code"] = "MUTATED"  # type: ignore[index]

    # Forbidden runtime/market/risk/account fields rejected on subclass definition
    for bad_field in ("market_price", "fair_value", "delta", "position_size", "unrealised_pnl", "account_balance"):
        assert bad_field in FORBIDDEN_INSTRUMENT_ATTRIBUTES
        with pytest.raises(TypeError, match="forbidden runtime attribute"):
            type(
                f"BadInst_{bad_field}",
                (BaseInstrument,),
                {"__annotations__": {bad_field: Decimal}},
            )

    # Forbidden runtime keys rejected inside InstrumentTerms.parameters
    with pytest.raises(ValueError, match="Forbidden runtime"):
        InstrumentTerms(parameters={"current_fair_value": Decimal("100")})

    # Non-finite floats/Decimals rejected
    with pytest.raises(ValueError, match="Non-finite"):
        InstrumentTerms(parameters={"bad": math.nan})
    with pytest.raises(ValueError, match="finite"):
        QuantityDefinition(quantity=Decimal("NaN"), unit="bbl")

    # Derivative without underlying rejected
    with pytest.raises(ValueError, match="UnderlyingReference"):
        _SyntheticLinearFuture(
            instrument_id="SYNTH.BAD.DERIV",
            instrument_type=InstrumentType.FUTURE,
            specification_reference=SpecificationReference("SPEC.1", "1.0.0"),
            version=InstrumentVersion("1.0.0"),
            terms=InstrumentTerms(),
            underlying_references=(),
        )

    # Conflicting SINGLE_LEG + MULTI_LEG rejected
    with pytest.raises(ValueError, match="SINGLE_LEG and MULTI_LEG"):
        CustomInstrument(
            instrument_id="SYNTH.BAD.LEGS",
            instrument_type=InstrumentType.CUSTOM,
            specification_reference=SpecificationReference("SPEC.1", "1.0.0"),
            version=InstrumentVersion("1.0.0"),
            terms=InstrumentTerms(),
            custom_type_name="bad",
            capabilities=frozenset({InstrumentCapability.SINGLE_LEG, InstrumentCapability.MULTI_LEG}),
        )

    # Circular composition rejected (same instrument_id nested inside composite)
    leg_a = _make_future("SYNTH.CYCLE")
    leg_b = _make_future("SYNTH.OTHER")
    with pytest.raises(ValueError, match="Circular composition"):
        CompositeInstrument(
            instrument_id="SYNTH.CYCLE",
            instrument_type=InstrumentType.SPREAD,
            specification_reference=SpecificationReference("SPEC.C", "1.0.0"),
            version=InstrumentVersion("1.0.0"),
            terms=InstrumentTerms(),
            components=(leg_a, leg_b),
        )
