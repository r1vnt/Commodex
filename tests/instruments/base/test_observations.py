"""Tests for commodex.instruments.base.observations (Sections 24.1-24.3)."""

from __future__ import annotations

from decimal import Decimal

from commodex.instruments.base.base import CustomInstrument
from commodex.instruments.base.enums import (
    DependencyType,
    InstrumentCapability,
    InstrumentType,
    UnderlyingType,
)
from commodex.instruments.base.observations import (
    MissingDataPolicy,
    ObservationRequirement,
    ObservationType,
    VALUATION_MODEL_INPUT_TYPES,
    get_missing_observation_requirements,
    get_observation_dependencies,
    get_required_observations,
    validate_observation_requirements,
)
from commodex.instruments.base.quantity import MeteredQuantity, NominatedQuantity
from commodex.instruments.base.types import (
    CalendarReference,
    InstrumentTerms,
    InstrumentVersion,
    ObservationReference,
    SettlementDefinition,
    UnderlyingReference,
)
from commodex.instruments.specifications.identifiers import InstrumentId
from commodex.instruments.specifications.types import SpecificationReference


def test_section_24_1_and_24_2_all_fourteen_types_and_model_roundtrip() -> None:
    assert {o.value for o in ObservationType} == {
        "terminal_price",
        "settlement_price",
        "periodic_fixing",
        "historical_price_path",
        "benchmark_average",
        "fx_fixing",
        "interest_rate",
        "metered_quantity",
        "nomination",
        "inventory",
        "production_quantity",
        "quality_measurement",
        "weather_observation",
        "registry_confirmation",
    }

    # Section 24.2 exact constructor shape + round-trip
    req = ObservationRequirement(
        observation_id="OBS.BRENT.AVG",
        observable_reference=ObservationReference(
            observation_id="PLATTS.DATED_BRENT",
            benchmark_id="BM.PLATTS.BRENT",
            calendar_id="CAL.PLATTS",
        ),
        observation_type=ObservationType.BENCHMARK_AVERAGE,
        observation_schedule_reference="SCHED.BRENT.DEC27.AVG",
        required_unit="bbl",
        required_currency="USD",
        missing_data_policy=MissingDataPolicy.FALLBACK,
    )
    assert req.requirement_id == "OBS.BRENT.AVG"
    assert req.unit == "bbl"
    assert req.currency == "USD"
    assert ObservationRequirement.from_dict(req.to_dict()) == req


def test_section_24_3_vanilla_option_excludes_implied_vol_and_covers_all_archetypes() -> None:
    # 1. Ordinary vanilla option -> TERMINAL_PRICE ONLY (NO implied volatility!)
    vanilla_opt = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:OPT:BRENT:VANILLA"),
        instrument_type=InstrumentType.OPTION,
        specification_reference=SpecificationReference("SPEC.BRENT.OPT", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="vanilla_call",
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
            calendar_references=(CalendarReference(calendar_id="CAL.ICE"),),
        ),
    )
    opt_obs = get_required_observations(vanilla_opt)
    assert [o.observation_type for o in opt_obs] == [ObservationType.TERMINAL_PRICE.value]
    assert all(o.observation_type not in VALUATION_MODEL_INPUT_TYPES for o in opt_obs)
    assert validate_observation_requirements(vanilla_opt).is_valid

    # Explicitly declaring implied_volatility as mandatory contractual observation MUST fail validation
    bad_vol_req = ObservationRequirement(
        observation_id="BAD.IMPLIED_VOL",
        observable_reference="VOL.BRENT.SURFACE",
        observation_type="implied_volatility",
        required=True,
    )
    vol_val = validate_observation_requirements(vanilla_opt, requirements=(bad_vol_req,))
    assert not vol_val.is_valid
    assert any(i.code == "VALUATION_INPUT_AS_CONTRACTUAL_OBSERVATION" for i in vol_val.issues)

    # 2. Barrier/Lookback option -> HISTORICAL_PRICE_PATH; Asian option -> BENCHMARK_AVERAGE
    barrier = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:OPT:BARRIER"),
        instrument_type=InstrumentType.OPTION,
        specification_reference=SpecificationReference("SPEC.OPT", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="barrier_option",
        capabilities=frozenset({InstrumentCapability.PATH_DEPENDENT}),
        terms=InstrumentTerms(
            currency="USD",
            calendar_references=(CalendarReference(calendar_id="CAL.ICE"),),
            parameters={"observation_schedule_reference": "SCHED.BARRIER.DAILY"},
        ),
    )
    assert get_required_observations(barrier)[0].observation_type == ObservationType.HISTORICAL_PRICE_PATH.value

    asian = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:OPT:ASIAN"),
        instrument_type=InstrumentType.OPTION,
        specification_reference=SpecificationReference("SPEC.OPT", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="asian_option",
        terms=InstrumentTerms(
            currency="USD",
            calendar_references=(CalendarReference(calendar_id="CAL.PLATTS"),),
            parameters={"payoff_style": "asian", "observation_schedule_reference": "SCHED.ASIAN.AVG"},
        ),
    )
    assert get_required_observations(asian)[0].observation_type == ObservationType.BENCHMARK_AVERAGE.value

    # 3. Cross-currency swap with metered quantity -> PERIODIC_FIXING + FX_FIXING + METERED_QUANTITY
    cross_swap = CustomInstrument(
        instrument_id=InstrumentId("COMMODEX:INST:PWR:SWAP:CROSS"),
        instrument_type=InstrumentType.SWAP,
        specification_reference=SpecificationReference("SPEC.PWR.SWAP", "1.0.0"),
        version=InstrumentVersion("1.0.0"),
        custom_type_name="cross_currency_power_swap",
        terms=InstrumentTerms(
            currency="EUR",
            quantity=MeteredQuantity(unit="MWh"),
            settlement_definition=SettlementDefinition(settlement_method="cash", settlement_currency="USD"),
            calendar_references=(CalendarReference(calendar_id="CAL.EPEX"),),
            parameters={"fx_reference": "FX.EURUSD.ECB"},
        ),
    )
    swap_types = {o.observation_type for o in get_required_observations(cross_swap)}
    assert {
        ObservationType.PERIODIC_FIXING.value,
        ObservationType.FX_FIXING.value,
        ObservationType.METERED_QUANTITY.value,
    } == swap_types

    # Dependencies include OBSERVATION, FX, CALENDAR
    deps = get_observation_dependencies(cross_swap)
    assert {DependencyType.OBSERVATION.value, DependencyType.FX.value, DependencyType.CALENDAR.value} <= {
        d.dependency_type for d in deps
    }

    # Missing observations detection
    missing_all = get_missing_observation_requirements(cross_swap, supplied_observations={})
    assert len(missing_all) == 3
    missing_some = get_missing_observation_requirements(
        cross_swap,
        supplied_observations={"FX.EURUSD.ECB": Decimal("1.08"), "COMMODEX:INST:PWR:SWAP:CROSS:METER": Decimal("744")},
    )
    assert [m.observation_type for m in missing_some] == [ObservationType.PERIODIC_FIXING.value]

    # 4. Storage (INVENTORY), Entitlement (REGISTRY_CONFIRMATION), Financing (INTEREST_RATE),
    #    Nominated physical + provisional assay (NOMINATION + QUALITY_MEASUREMENT), Weather (WEATHER_OBSERVATION)
    for inst, expected_types in (
        (
            CustomInstrument(
                instrument_id=InstrumentId("COMMODEX:INST:STOR:1"),
                instrument_type=InstrumentType.STORAGE,
                specification_reference=SpecificationReference("SPEC.STOR", "1.0.0"),
                version=InstrumentVersion("1.0.0"),
                custom_type_name="storage",
                terms=InstrumentTerms(currency="EUR"),
            ),
            {ObservationType.INVENTORY.value},
        ),
        (
            CustomInstrument(
                instrument_id=InstrumentId("COMMODEX:INST:EUA:1"),
                instrument_type=InstrumentType.ENTITLEMENT,
                specification_reference=SpecificationReference("SPEC.EUA", "1.0.0"),
                version=InstrumentVersion("1.0.0"),
                custom_type_name="eua",
                terms=InstrumentTerms(currency="EUR"),
            ),
            {ObservationType.REGISTRY_CONFIRMATION.value},
        ),
        (
            CustomInstrument(
                instrument_id=InstrumentId("COMMODEX:INST:FIN:1"),
                instrument_type=InstrumentType.FINANCING,
                specification_reference=SpecificationReference("SPEC.FIN", "1.0.0"),
                version=InstrumentVersion("1.0.0"),
                custom_type_name="loan",
                terms=InstrumentTerms(currency="USD"),
            ),
            {ObservationType.INTEREST_RATE.value},
        ),
        (
            CustomInstrument(
                instrument_id=InstrumentId("COMMODEX:INST:GAS:NOM"),
                instrument_type=InstrumentType.PHYSICAL,
                specification_reference=SpecificationReference("SPEC.GAS", "1.0.0"),
                version=InstrumentVersion("1.0.0"),
                custom_type_name="gas_supply",
                capabilities=frozenset({InstrumentCapability.PROVISIONALLY_PRICED}),
                terms=InstrumentTerms(currency="EUR", quantity=NominatedQuantity(unit="MWh")),
            ),
            {ObservationType.NOMINATION.value, ObservationType.QUALITY_MEASUREMENT.value},
        ),
        (
            CustomInstrument(
                instrument_id=InstrumentId("COMMODEX:INST:WX:HDD"),
                instrument_type=InstrumentType.STRUCTURED,
                specification_reference=SpecificationReference("SPEC.WX", "1.0.0"),
                version=InstrumentVersion("1.0.0"),
                custom_type_name="weather_swap",
                underlying_references=(
                    UnderlyingReference(
                        reference_id="OBS.LON.HDD",
                        underlying_type=UnderlyingType.WEATHER_OBSERVATION,
                        unit="degC",
                    ),
                ),
                terms=InstrumentTerms(currency="GBP"),
            ),
            {ObservationType.WEATHER_OBSERVATION.value},
        ),
    ):
        found = {o.observation_type for o in get_required_observations(inst)}
        assert expected_types <= found
