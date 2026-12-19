"""Tests for commodex.instruments.base.underlying (Sections 18.1-18.3)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from fractions import Fraction

import pytest

from commodex.core.calendar.types import DateRange, DeliveryPeriod, UTCTimestamp
from commodex.instruments.base.base import CustomInstrument
from commodex.instruments.base.context import InstrumentResolutionContext
from commodex.instruments.base.enums import (
    DependencyType,
    InstrumentCapability,
    InstrumentType,
    UnderlyingType,
    ValidationSeverity,
)
from commodex.instruments.base.quantity import FixedQuantity
from commodex.instruments.base.references import (
    BenchmarkReference,
    GradeReference,
    IndexReference,
    LocationReference,
    ProductReference,
)
from commodex.instruments.base.types import (
    CalendarReference,
    InstrumentReference,
    InstrumentTerms,
    InstrumentVersion,
    ObservationReference,
    SettlementDefinition,
    UnderlyingReference,
)
from commodex.instruments.base.underlying import (
    NON_TRADABLE_UNDERLYING_TYPES,
    TRADABLE_UNDERLYING_TYPES,
    UnderlyingSelectionMechanism,
    UnderlyingSelectionRule,
    UnderlyingSpecification,
    UnderlyingTradability,
    get_underlying,
    get_underlying_dependencies,
    get_underlying_quantity_basis,
    get_underlying_type,
    get_underlyings,
    resolve_underlying,
    resolve_underlying_reference,
    validate_underlying,
    validate_underlying_compatibility,
)
from commodex.instruments.specifications.identifiers import (
    CommodityId,
    InstrumentId,
    ProductId,
)
from commodex.instruments.specifications.types import SpecificationReference


class _DummyResolver:
    def __init__(self, items=None):
        self.items = dict(items or {})

    def resolve(self, key, **kwargs):
        return self.items.get(str(key))

    def get_instrument(self, instrument_id, **kwargs):
        return self.items.get(str(instrument_id))

    def get_calendar(self, calendar_id, **kwargs):
        return self.items.get(str(calendar_id))

    def get_product(self, product_id, **kwargs):
        return self.items.get(str(product_id))


def test_section_18_1_all_eighteen_categories_and_non_tradable_observables() -> None:
    expected_18 = {
        UnderlyingType.COMMODITY,
        UnderlyingType.GRADE,
        UnderlyingType.COMMODITY_LOCATION,
        UnderlyingType.SPOT,
        UnderlyingType.FUTURE,
        UnderlyingType.FORWARD,
        UnderlyingType.SWAP,
        UnderlyingType.OPTION,
        UnderlyingType.BENCHMARK,
        UnderlyingType.INDEX,
        UnderlyingType.SPREAD,
        UnderlyingType.BASKET,
        UnderlyingType.WEATHER_OBSERVATION,
        UnderlyingType.PHYSICAL_SERVICE,
        UnderlyingType.ENTITLEMENT,
        UnderlyingType.INTEREST_RATE,
        UnderlyingType.FX_RATE,
        UnderlyingType.CUSTOM_OBSERVABLE,
    }
    assert len(expected_18) == 18

    # Non-tradable underlyings MUST NOT require a tradable InstrumentId
    weather = UnderlyingSpecification(
        underlying_id="OBS.WEATHER.LON.HDD",
        underlying_type=UnderlyingType.WEATHER_OBSERVATION,
        observation_reference=ObservationReference(
            observation_id="MET.LONDON.HDD",
            observation_type="temperature_index",
            calendar_id="CAL.UK.WEATHER",
        ),
        unit="degC",
    )
    assert weather.is_tradable is False
    assert weather.tradability is UnderlyingTradability.NON_TRADABLE
    assert weather.instrument_reference is None
    assert validate_underlying(weather).is_valid
    resolved_weather = resolve_underlying_reference(weather)
    assert resolved_weather.is_tradable is False
    assert resolved_weather.resolved_instrument_id is None
    assert resolved_weather.resolved_observation_id == "MET.LONDON.HDD"

    # Benchmark, FX, interest rate, physical service, custom observable without InstrumentId
    for uid, utype in (
        ("BM.DATED_BRENT", UnderlyingType.BENCHMARK),
        ("FX.EURUSD", UnderlyingType.FX_RATE),
        ("IR.SOFR.3M", UnderlyingType.INTEREST_RATE),
        ("SVC.TTF.STORAGE", UnderlyingType.PHYSICAL_SERVICE),
        ("CUSTOM.PROPRIETARY.INDEX", UnderlyingType.CUSTOM_OBSERVABLE),
    ):
        spec = UnderlyingSpecification(
            underlying_id=uid,
            underlying_type=utype,
            benchmark_reference=BenchmarkReference(benchmark_id=uid) if utype is UnderlyingType.BENCHMARK else None,
        )
        assert spec.is_tradable is False
        assert validate_underlying(spec).is_valid
        assert utype in NON_TRADABLE_UNDERLYING_TYPES

    assert UnderlyingType.FUTURE in TRADABLE_UNDERLYING_TYPES
    assert UnderlyingType.SPOT in TRADABLE_UNDERLYING_TYPES
    assert UnderlyingType.ENTITLEMENT in TRADABLE_UNDERLYING_TYPES

    # Round-trip serialisation of rich grade + location underlying
    hub_gas = UnderlyingSpecification(
        underlying_id="UND.GAS.TTF",
        underlying_type=UnderlyingType.COMMODITY_LOCATION,
        commodity_id=CommodityId("NATURAL_GAS"),
        grade_reference=GradeReference(grade_id="H_GAS"),
        location_reference=LocationReference(location_id="TTF"),
        unit="MWh",
        currency="EUR",
    )
    assert UnderlyingSpecification.from_dict(hub_gas.to_dict()) == hub_gas
    assert validate_underlying(hub_gas).is_valid


def test_section_18_2_all_thirteen_selection_mechanisms_and_calendar_delegation() -> None:
    assert len(UnderlyingSelectionMechanism) == 13

    fut = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:BRENT:2027Z"),
        instrument_type=InstrumentType.FUTURE,
        specification_reference=SpecificationReference("SPEC.BRENT", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="future",
        terms=InstrumentTerms(currency="USD", quantity=FixedQuantity(quantity_per_lot=Decimal("1000"), unit="bbl")),
    )
    ctx = InstrumentResolutionContext(
        effective_date=date(2027, 6, 15),
        as_of=UTCTimestamp(datetime(2027, 6, 15, 12, 0, tzinfo=timezone.utc)),
        specification_resolver=_DummyResolver({"BRENT_FUT": {"product": "BRENT_FUT"}}),
        calendar_resolver=_DummyResolver(),
        convention_resolver=_DummyResolver(),
        instrument_resolver=_DummyResolver({"COMMODEX:INST:BRENT:2027Z": fut}),
    )

    # 1. EXPLICIT_INSTRUMENT
    u_inst = UnderlyingSpecification(
        underlying_id="UND.BRENT.Z27",
        underlying_type=UnderlyingType.FUTURE,
        instrument_reference=InstrumentReference(instrument_id=fut.instrument_id),
        selection_rule=UnderlyingSelectionRule(
            mechanism=UnderlyingSelectionMechanism.EXPLICIT_INSTRUMENT,
            instrument_reference=InstrumentReference(instrument_id=fut.instrument_id),
        ),
        unit="bbl",
        currency="USD",
        lot_size=Decimal("1000"),
    )
    r1 = resolve_underlying_reference(u_inst, context=ctx)
    assert r1.resolved_instrument is fut
    assert r1.resolved_instrument_id == fut.instrument_id

    # 2. EXPLICIT_PRODUCT
    u_prod = UnderlyingSpecification(
        underlying_id="UND.BRENT.PROD",
        underlying_type=UnderlyingType.FUTURES_PRODUCT,
        selection_rule=UnderlyingSelectionRule(
            mechanism=UnderlyingSelectionMechanism.EXPLICIT_PRODUCT,
            product_reference=ProductReference(product_id=ProductId("BRENT_FUT")),
        ),
    )
    r2 = resolve_underlying_reference(u_prod, context=ctx)
    assert r2.resolved_product_id == ProductId("BRENT_FUT")

    # 3. FIXED_CONTRACT_MONTH (delegated to Core Calendar prompts.resolution!)
    u_fcm = UnderlyingSpecification(
        underlying_id="UND.BRENT.DEC27",
        underlying_type=UnderlyingType.FUTURE,
        selection_rule=UnderlyingSelectionRule(
            mechanism=UnderlyingSelectionMechanism.FIXED_CONTRACT_MONTH,
            contract_month="2027-12",
        ),
    )
    r3 = resolve_underlying_reference(u_fcm, context=ctx)
    assert r3.resolved_date_range == DateRange(date(2027, 12, 1), date(2028, 1, 1))
    assert r3.diagnostics["delegated_to"] == "core.calendar.prompts"

    # 4. FIXED_PROMPT_DATE
    u_fpd = UnderlyingSpecification(
        underlying_id="UND.LME.COPPER.PROMPT",
        underlying_type=UnderlyingType.FORWARD,
        selection_rule=UnderlyingSelectionRule(
            mechanism=UnderlyingSelectionMechanism.FIXED_PROMPT_DATE,
            prompt_date=date(2027, 9, 15),
        ),
    )
    r4 = resolve_underlying_reference(u_fpd, context=ctx)
    assert r4.resolved_prompt_date == date(2027, 9, 15)

    # 5-7. RELATIVE_CONTRACT_MONTH, FRONT_MONTH, NTH_ELIGIBLE_MONTH via Core Calendar
    for mech, kwargs, expected_start in (
        (UnderlyingSelectionMechanism.FRONT_MONTH, {}, date(2027, 7, 1)),
        (UnderlyingSelectionMechanism.RELATIVE_CONTRACT_MONTH, {"relative_month_offset": 2}, date(2027, 8, 1)),
        (UnderlyingSelectionMechanism.NTH_ELIGIBLE_MONTH, {"nth_eligible": 3}, date(2027, 9, 1)),
    ):
        u_rel = UnderlyingSpecification(
            underlying_id=f"UND.{mech.value}",
            underlying_type=UnderlyingType.FUTURE,
            selection_rule=UnderlyingSelectionRule(mechanism=mech, **kwargs),
        )
        # Must fail without explicit context date (never uses system clock)
        with pytest.raises(ValueError, match="effective_date or as_of"):
            resolve_underlying_reference(u_rel)
        res = resolve_underlying_reference(u_rel, context=ctx)
        assert res.resolved_date_range is not None
        assert res.resolved_date_range.start == expected_start

    # 8. DELIVERY_MATCHED_INSTRUMENT
    dp = DeliveryPeriod(DateRange(date(2027, 12, 1), date(2028, 1, 1)), timezone="UTC")
    u_dm = UnderlyingSpecification(
        underlying_id="UND.DELIV.MATCH",
        underlying_type=UnderlyingType.FORWARD,
        selection_rule=UnderlyingSelectionRule(
            mechanism=UnderlyingSelectionMechanism.DELIVERY_MATCHED_INSTRUMENT,
            delivery_period=dp,
        ),
    )
    r8 = resolve_underlying_reference(u_dm, context=ctx)
    assert r8.resolved_delivery_period == dp

    # 9. ROLLING_REFERENCE (delegated to Calendar-backed rolling_selector)
    u_roll = UnderlyingSpecification(
        underlying_id="UND.ROLL.FRONT",
        underlying_type=UnderlyingType.FUTURE,
        selection_rule=UnderlyingSelectionRule(
            mechanism=UnderlyingSelectionMechanism.ROLLING_REFERENCE,
            roll_schedule_id="ROLL.BRENT.5BD",
            calendar_id="CAL.ICE.BRENT",
        ),
    )
    r9 = resolve_underlying_reference(
        u_roll,
        context=ctx,
        rolling_selector=lambda **kw: fut,
    )
    assert r9.resolved_instrument is fut

    # 10. BENCHMARK_REFERENCE
    u_bm = UnderlyingSpecification(
        underlying_id="UND.BM.PLATTS",
        underlying_type=UnderlyingType.BENCHMARK,
        benchmark_reference=BenchmarkReference(benchmark_id="PLATTS.DATED_BRENT", calendar_id="CAL.PLATTS"),
        selection_rule=UnderlyingSelectionRule(
            mechanism=UnderlyingSelectionMechanism.BENCHMARK_REFERENCE,
            benchmark_reference=BenchmarkReference(benchmark_id="PLATTS.DATED_BRENT", calendar_id="CAL.PLATTS"),
        ),
    )
    r10 = resolve_underlying_reference(u_bm, context=ctx)
    assert r10.resolved_benchmark_id == "PLATTS.DATED_BRENT"

    # 11. COMPOSITE_REFERENCE (spread / basket)
    u_comp = UnderlyingSpecification(
        underlying_id="UND.CRACK.SPREAD",
        underlying_type=UnderlyingType.SPREAD,
        components=(u_inst, u_bm),
        selection_rule=UnderlyingSelectionRule(
            mechanism=UnderlyingSelectionMechanism.COMPOSITE_REFERENCE,
            component_underlyings=(u_inst, u_bm),
        ),
    )
    r11 = resolve_underlying_reference(u_comp, context=ctx)
    assert len(r11.resolved_components) == 2

    # 12. CONDITIONAL_REFERENCE
    u_cond = UnderlyingSpecification(
        underlying_id="UND.COND.SWITCH",
        underlying_type=UnderlyingType.BENCHMARK,
        selection_rule=UnderlyingSelectionRule(
            mechanism=UnderlyingSelectionMechanism.CONDITIONAL_REFERENCE,
            condition_expression="if_disrupted_use_fallback",
        ),
    )
    r12 = resolve_underlying_reference(u_cond, context=ctx, condition_evaluator=lambda **kw: u_bm)
    assert r12.resolved_benchmark_id == "PLATTS.DATED_BRENT"

    # 13. CUSTOM_SELECTION_RULE
    u_cust = UnderlyingSpecification(
        underlying_id="UND.CUSTOM.RULE",
        underlying_type=UnderlyingType.CUSTOM_OBSERVABLE,
        selection_rule=UnderlyingSelectionRule(
            mechanism=UnderlyingSelectionMechanism.CUSTOM_SELECTION_RULE,
            custom_rule_id="RULE.PROPRIETARY.V1",
        ),
    )
    r13 = resolve_underlying_reference(u_cust, context=ctx, custom_selector=lambda **kw: "SELECTED_TARGET")
    assert r13.resolved_target == "SELECTED_TARGET"


def test_section_18_3_all_nine_public_functions_and_compatibility_validation() -> None:
    bm_spec = UnderlyingSpecification(
        underlying_id="UND.GAS.TTF.BM",
        underlying_type=UnderlyingType.BENCHMARK,
        commodity_id=CommodityId("NATURAL_GAS"),
        benchmark_reference=BenchmarkReference(benchmark_id="ICIS.TTF.MA", calendar_id="CAL.TTF", unit="MWh", currency="EUR"),
        calendar_reference=CalendarReference(calendar_id="CAL.TTF"),
        unit="MWh",
        currency="EUR",
        lot_size=Decimal("1000"),
    )
    inst = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:TTF:SWAP"),
        instrument_type=InstrumentType.SWAP,
        specification_reference=SpecificationReference("SPEC.TTF.SWAP", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="swap",
        terms=InstrumentTerms(
            currency="EUR",
            quantity=FixedQuantity(quantity_per_lot=Decimal("1000"), unit="MWh"),
            settlement_definition=SettlementDefinition(settlement_method="cash"),
        ),
        underlying_references=(bm_spec.to_reference(),),
    )

    # get_underlying / get_underlyings / get_underlying_type
    primary = get_underlying(inst, strict=True)
    assert primary is not None
    assert primary.reference_id == "UND.GAS.TTF.BM"
    assert len(get_underlyings(inst)) == 1
    assert get_underlying_type(inst) is UnderlyingType.BENCHMARK

    # get_underlying_quantity_basis (Core Units dimension derived)
    basis = get_underlying_quantity_basis(inst)
    assert basis.unit == "MWh"
    assert basis.dimension is not None and "energy" in basis.dimension.lower()
    assert basis.currency == "EUR"
    assert basis.lot_size == Decimal("1000")
    assert basis.is_tradable is False

    # resolve_underlying
    resolved = resolve_underlying(inst)
    assert resolved.resolved_benchmark_id == "ICIS.TTF.MA"

    # get_underlying_dependencies
    deps = get_underlying_dependencies(bm_spec)
    dep_types = {d.dependency_type for d in deps}
    assert {DependencyType.UNDERLYING, DependencyType.OBSERVATION, DependencyType.CALENDAR} <= dep_types

    # validate_underlying_compatibility: compatible cash swap passes
    assert validate_underlying_compatibility(inst).is_valid

    # Physical delivery instrument referencing Weather/FX observable must FAIL compatibility
    phys_inst = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:PHYS:BAD"),
        instrument_type=InstrumentType.PHYSICAL,
        specification_reference=SpecificationReference("SPEC.PHYS", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="physical_supply",
        terms=InstrumentTerms(
            currency="USD",
            quantity=FixedQuantity(quantity_per_lot=Decimal("1000"), unit="bbl"),
            settlement_definition=SettlementDefinition(settlement_method="physical"),
        ),
        capabilities=frozenset({InstrumentCapability.PHYSICAL, InstrumentCapability.PHYSICALLY_SETTLEABLE}),
    )
    fx_und = UnderlyingSpecification(
        underlying_id="UND.FX.EURUSD",
        underlying_type=UnderlyingType.FX_RATE,
        currency="USD",
    )
    bad_phys = validate_underlying_compatibility(phys_inst, fx_und)
    assert not bad_phys.is_valid
    assert any(i.code == "INCOMPATIBLE_PHYSICAL_UNDERLYING" for i in bad_phys.issues)

    # Cross-dimension mass vs volume warns (requires density/conversion factor)
    tonne_und = UnderlyingSpecification(
        underlying_id="UND.CRUDE.TONNE",
        underlying_type=UnderlyingType.COMMODITY,
        commodity_id=CommodityId("CRUDE_OIL"),
        unit="t",
        currency="USD",
    )
    conv_res = validate_underlying_compatibility(phys_inst, tonne_und)
    assert conv_res.is_valid  # Warning, not hard error
    assert any(
        i.code == "UNDERLYING_UNIT_CONVERSION_REQUIRED" and i.severity is ValidationSeverity.WARNING
        for i in conv_res.issues
    )

    # Completely incompatible unit dimensions (bbl volume vs day time) fails with ERROR
    time_und = UnderlyingSpecification(
        underlying_id="UND.TIME.BAD",
        underlying_type=UnderlyingType.COMMODITY,
        unit="day",
        currency="USD",
    )
    dim_err = validate_underlying_compatibility(phys_inst, time_und)
    assert not dim_err.is_valid
    assert any(i.code == "INCOMPATIBLE_UNDERLYING_UNIT_DIMENSION" for i in dim_err.issues)

    # Invalid selection rule missing required fields fails validate_underlying
    broken_rule = UnderlyingSpecification(
        underlying_id="UND.BROKEN",
        underlying_type=UnderlyingType.COMMODITY_LOCATION,
        selection_rule=UnderlyingSelectionRule(mechanism=UnderlyingSelectionMechanism.FIXED_CONTRACT_MONTH),
    )
    val_broken = validate_underlying(broken_rule)
    assert not val_broken.is_valid
    codes = {i.code for i in val_broken.issues}
    assert "COMMODITY_LOCATION_MISSING_LOCATION" in codes
    assert "FIXED_CONTRACT_MONTH_MISSING_VALUE" in codes
