"""Tests for commodex.instruments.base.exposure (Sections 17.1 - 17.4)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import json

from commodex.core.calendar.types import DateRange, DeliveryPeriod, UTCTimestamp
from commodex.instruments.base.base import CompositeInstrument, CustomInstrument
from commodex.instruments.base.enums import (
    InstrumentCapability,
    InstrumentType,
    UnderlyingType,
)
from commodex.instruments.base.exposure import (
    ExposureType,
    InstrumentExposure,
    aggregate_compatible_exposures,
    get_benchmark_exposure,
    get_contingent_exposures,
    get_contractual_exposure,
    get_currency_exposure,
    get_delivery_exposure,
    get_leg_exposures,
    get_physical_exposure,
    get_remaining_exposure,
    normalise_exposure,
)
from commodex.instruments.base.quantity import FixedQuantity, RateQuantity
from commodex.instruments.base.references import BenchmarkReference, GradeReference, LocationReference
from commodex.instruments.base.terms import CurrencyTerms, DeliveryTerms, PricingTerms, build_instrument_terms
from commodex.instruments.base.types import (
    InstrumentTerms,
    InstrumentVersion,
    SettlementDefinition,
    SpecificationReference,
    UnderlyingReference,
)
from commodex.instruments.lifecycle.enums import (
    CalendarLifecycleState,
    LifecycleEventStatus,
    LifecycleEventType,
)
from commodex.instruments.lifecycle.types import LifecycleEvent, LifecycleSnapshot, LifecycleState


def test_section_17_1_to_17_3_exposures_normalisation_and_option_vs_future_separation() -> None:
    assert len(ExposureType) == 13

    jan = DeliveryPeriod(interval=DateRange(date(2027, 1, 1), date(2027, 2, 1)), timezone="UTC", commodity="POWER")
    loc = LocationReference(location_id="LOC.TTF_HUB", location_type="hub", timezone="UTC")
    grade = GradeReference(grade_id="GRADE.H_GAS", commodity_id="NATURAL_GAS")

    # 1. Physical power rate-based contract (10 MW * 744h = 7,440 MWh) with benchmark & multi-currency terms
    power_inst = CustomInstrument(
        instrument_id="COMMODEX:INST:PWR:202701",
        instrument_type=InstrumentType.FORWARD,
        specification_reference=SpecificationReference("SPEC.PWR", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="power_forward",
        terms=build_instrument_terms(
            delivery=DeliveryTerms(
                delivery_mechanism="grid_delivery",
                location_reference=loc,
                grade_reference=grade,
                delivery_start=date(2027, 1, 1),
                delivery_end=date(2027, 1, 31),
            ),
            pricing=PricingTerms(benchmark_reference=BenchmarkReference(benchmark_id="BENCH.EPEX", currency="EUR", unit="EUR/MWh")),
            currency=CurrencyTerms(quotation_currency="EUR", contract_currency="EUR", settlement_currency="USD"),
            settlement_definition=SettlementDefinition(settlement_method="physical", settlement_currency="USD", delivery_mechanism="grid_delivery"),
            quantity=None,
        ),
        underlying_references=(
            UnderlyingReference(reference_id="UND.PWR", underlying_type=UnderlyingType.COMMODITY, commodity_id="POWER", unit="MWh", currency="EUR"),
        ),
        capabilities=frozenset({InstrumentCapability.PHYSICAL, InstrumentCapability.LINEAR}),
    )
    # Attach RateQuantity onto terms cleanly
    power_with_rate = CustomInstrument(
        instrument_id=power_inst.instrument_id,
        instrument_type=power_inst.instrument_type,
        specification_reference=power_inst.specification_reference,
        version=power_inst.version,
        custom_type_name="power_forward",
        terms=InstrumentTerms(
            currency=CurrencyTerms(quotation_currency="EUR", contract_currency="EUR", settlement_currency="USD"),
            delivery=power_inst.terms.delivery,
            pricing=power_inst.terms.pricing,
            settlement_definition=power_inst.terms.settlement_definition,
            quantity=RateQuantity(rate_per_contract=Decimal("10"), rate_unit="MW", duration_unit="hour", unit="MWh", delivery_period=jan),
        ),
        underlying_references=power_inst.underlying_references,
        capabilities=power_inst.capabilities,
    )

    exps = get_contractual_exposure(power_with_rate)
    assert len(exps) == 1
    assert exps[0].quantity_amount == Decimal("7440")
    assert exps[0].exposure_type == ExposureType.ENERGY.value
    assert exps[0].is_contingent is False
    assert exps[0].location_reference == loc
    assert exps[0].grade_reference == grade

    # Round-trip InstrumentExposure with DeliveryPeriod, LocationReference, and GradeReference
    rt = InstrumentExposure.from_dict(json.loads(json.dumps(exps[0].to_dict())))
    assert rt.quantity_amount == Decimal("7440")
    assert rt.location_reference == loc
    assert rt.grade_reference == grade

    assert len(get_physical_exposure(power_with_rate)) == 1
    assert len(get_delivery_exposure(power_with_rate)) == 1
    assert get_benchmark_exposure(power_with_rate)[0].underlying_reference.reference_id == "BENCH.EPEX"
    ccys = {e.currency for e in get_currency_exposure(power_with_rate)}
    assert ccys == {"EUR", "USD"}
    assert {e.currency for e in get_currency_exposure(power_with_rate, base_currency="EUR")} == {"USD"}

    # 2. Section 17.4: Option on 100 futures contracts MUST NOT merge with linear 100 futures contracts!
    und_fut = UnderlyingReference(reference_id="UND.CL.FUT", underlying_type=UnderlyingType.FUTURE, commodity_id="CRUDE_OIL", unit="barrel", currency="USD")
    fut_inst = CustomInstrument(
        instrument_id="COMMODEX:INST:CL:2027Z",
        instrument_type=InstrumentType.FUTURE,
        specification_reference=SpecificationReference("SPEC.CL", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="crude_future",
        terms=InstrumentTerms(
            currency="USD",
            quantity=FixedQuantity(quantity_per_lot=Decimal("1000"), lot_count=Decimal("100"), unit="barrel"),
            settlement_definition=SettlementDefinition(settlement_method="cash", settlement_currency="USD"),
        ),
        underlying_references=(und_fut,),
        capabilities=frozenset({InstrumentCapability.FINANCIAL, InstrumentCapability.DERIVATIVE, InstrumentCapability.LINEAR}),
    )
    opt_inst = CustomInstrument(
        instrument_id="COMMODEX:INST:CL_OPT:2027Z",
        instrument_type=InstrumentType.OPTION,
        specification_reference=SpecificationReference("SPEC.CL.OPT", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="crude_option",
        terms=InstrumentTerms(
            currency="USD",
            quantity=FixedQuantity(quantity_per_lot=Decimal("1000"), lot_count=Decimal("100"), unit="barrel"),
            settlement_definition=SettlementDefinition(settlement_method="cash", settlement_currency="USD"),
        ),
        underlying_references=(und_fut,),
        capabilities=frozenset({InstrumentCapability.FINANCIAL, InstrumentCapability.DERIVATIVE, InstrumentCapability.NON_LINEAR}),
    )

    fut_exp = get_contractual_exposure(fut_inst)[0]
    opt_exp = get_contractual_exposure(opt_inst)[0]
    assert fut_exp.is_contingent is False and fut_exp.is_linear is True
    assert opt_exp.is_contingent is True and opt_exp.is_linear is False
    assert get_contingent_exposures((fut_exp, opt_exp)) == (opt_exp,)
    assert get_physical_exposure(fut_inst) == ()

    # Aggregating fut_exp + opt_exp MUST keep them separate (2 entries, NOT 200,000 linear barrels!)
    agg_mixed = aggregate_compatible_exposures((fut_exp, opt_exp))
    assert len(agg_mixed) == 2

    # Compatible linear exposures in different mass units (1000 kg + 2 tonne) aggregate cleanly to 3 tonne
    e_kg = InstrumentExposure(
        underlying_reference=UnderlyingReference(reference_id="UND.CU", commodity_id="COPPER", unit="kg"),
        quantity_amount=Decimal("1000"),
        unit="kg",
        currency="USD",
    )
    e_t = InstrumentExposure(
        underlying_reference=UnderlyingReference(reference_id="UND.CU", commodity_id="COPPER", unit="tonne"),
        quantity_amount=Decimal("2"),
        unit="tonne",
        currency="USD",
    )
    assert normalise_exposure(e_kg, target_unit="tonne").quantity_amount == Decimal("1")
    agg_mass = aggregate_compatible_exposures((e_kg, e_t), target_unit="tonne")
    assert len(agg_mass) == 1
    assert agg_mass[0].quantity_amount == Decimal("3")
    assert agg_mass[0].exposure_type == ExposureType.MASS.value

    # Composite instrument leg exposure extraction
    comp = CompositeInstrument(
        instrument_id="COMMODEX:INST:COMP:1",
        instrument_type=InstrumentType.SPREAD,
        specification_reference=SpecificationReference("SPEC.SPREAD", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        terms=InstrumentTerms(currency="USD"),
        components=(fut_inst, opt_inst),
        component_weights=(Decimal("1"), Decimal("-1")),
    )
    comp_exps = get_leg_exposures(comp)
    assert len(comp_exps) == 2


def test_section_17_3_get_remaining_exposure_consumes_lifecycle_snapshot() -> None:
    # 1. Partial physical delivery reduces remaining exposure without mutating instrument
    cargo = CustomInstrument(
        instrument_id="COMMODEX:INST:CARGO:202706",
        instrument_type=InstrumentType.PHYSICAL,
        specification_reference=SpecificationReference("SPEC.CARGO", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="crude_cargo",
        terms=InstrumentTerms(
            currency="USD",
            quantity=FixedQuantity(quantity_per_lot=Decimal("10000"), unit="barrel"),
            settlement_definition=SettlementDefinition(settlement_method="physical", delivery_mechanism="vessel_loading"),
        ),
        underlying_references=(UnderlyingReference(reference_id="UND.BRENT", commodity_id="CRUDE_OIL", unit="barrel"),),
        capabilities=frozenset({InstrumentCapability.PHYSICAL, InstrumentCapability.LINEAR}),
    )
    snap_partial = LifecycleSnapshot(
        snapshot_id="SNAP.PARTIAL",
        lifecycle_id="LC.CARGO.1",
        instrument_id="COMMODEX:INST:CARGO:202706",
        state=LifecycleState(
            lifecycle_id="LC.CARGO.1",
            instrument_id="COMMODEX:INST:CARGO:202706",
            state=CalendarLifecycleState.DELIVERY_ELIGIBLE,
        ),
        as_of=UTCTimestamp(datetime(2027, 6, 10, 12, 0, tzinfo=timezone.utc)),
        events=(
            LifecycleEvent(
                event_id="EV.DEL.1",
                instrument_id="COMMODEX:INST:CARGO:202706",
                event_type=LifecycleEventType.PARTIAL_DELIVERY,
                status=LifecycleEventStatus.COMPLETED,
                occurred_at=date(2027, 6, 8),
                payload={"accepted_quantity": Decimal("4000")},
            ),
        ),
    )
    rem_partial = get_remaining_exposure(cargo, lifecycle_snapshot=snap_partial)
    assert len(rem_partial) == 1
    assert rem_partial[0].quantity_amount == Decimal("6000")

    # 2. Rate-based delivery period decays remaining exposure proportionally to remaining delivery hours
    jan = DeliveryPeriod(interval=DateRange(date(2027, 1, 1), date(2027, 2, 1)), timezone="UTC", commodity="POWER")
    power = CustomInstrument(
        instrument_id="COMMODEX:INST:PWR:JAN",
        instrument_type=InstrumentType.FORWARD,
        specification_reference=SpecificationReference("SPEC.PWR", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="power_fwd",
        terms=InstrumentTerms(
            currency="EUR",
            quantity=RateQuantity(rate_per_contract=Decimal("10"), rate_unit="MW", duration_unit="hour", unit="MWh", delivery_period=jan),
            settlement_definition=SettlementDefinition(settlement_method="physical", delivery_mechanism="grid_delivery"),
        ),
        underlying_references=(UnderlyingReference(reference_id="UND.PWR", commodity_id="POWER", unit="MWh"),),
        capabilities=frozenset({InstrumentCapability.PHYSICAL, InstrumentCapability.LINEAR}),
    )
    snap_mid_jan = LifecycleSnapshot(
        snapshot_id="SNAP.MIDJAN",
        lifecycle_id="LC.PWR.1",
        instrument_id="COMMODEX:INST:PWR:JAN",
        state=LifecycleState(
            lifecycle_id="LC.PWR.1",
            instrument_id="COMMODEX:INST:PWR:JAN",
            state=CalendarLifecycleState.DELIVERY_ELIGIBLE,
        ),
        as_of=UTCTimestamp(datetime(2027, 1, 22, 0, 0, tzinfo=timezone.utc)),  # 10 days left (Jan 22..31 = 240h)
    )
    rem_pwr = get_remaining_exposure(power, lifecycle_snapshot=snap_mid_jan)
    assert rem_pwr[0].quantity_amount == Decimal("2400")

    # 3. Completed/lapsed snapshot yields zero remaining exposures
    snap_done = LifecycleSnapshot(
        snapshot_id="SNAP.DONE",
        lifecycle_id="LC.CARGO.1",
        instrument_id="COMMODEX:INST:CARGO:202706",
        state=LifecycleState(
            lifecycle_id="LC.CARGO.1",
            instrument_id="COMMODEX:INST:CARGO:202706",
            state="completed",
        ),
        as_of=UTCTimestamp(datetime(2027, 6, 30, 12, 0, tzinfo=timezone.utc)),
    )
    assert get_remaining_exposure(cargo, lifecycle_snapshot=snap_done) == ()
