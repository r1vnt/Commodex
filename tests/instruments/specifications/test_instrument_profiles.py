"""Unit tests for commodex.instruments.specifications.instrument_profiles (Section 18)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from commodex.instruments.specifications.contractual import (
    CapacityFirmness,
    CapacityRightsSpecification,
    CapacityType,
    ContractualSpecification,
    StorageFacilityType,
    StorageRightsSpecification,
)
from commodex.instruments.specifications.enums import (
    CommoditySector,
    InstrumentType,
    MarketType,
    SettlementType,
)
from commodex.instruments.specifications.instrument_profiles import (
    ALL_INSTRUMENT_PROFILES,
    compose_profiles,
    get_instrument_profile,
    list_instrument_profiles,
)
from commodex.instruments.specifications.pricing import (
    FloatingPriceSpecification,
    PricingMethod,
    PricingPeriodAnchor,
    PricingPeriodSpecification,
    PricingSpecification,
)


def test_all_14_instrument_profiles_registered() -> None:
    assert len(ALL_INSTRUMENT_PROFILES) == 14
    assert len(list_instrument_profiles()) == 14
    expected = {
        "spot", "forward", "future", "swap", "option", "spread", "basket",
        "physical", "structured", "capacity", "storage", "freight", "weather", "entitlement",
    }
    assert {p.instrument_family for p in ALL_INSTRUMENT_PROFILES} == expected
    for fam in expected:
        prof = get_instrument_profile(fam)
        assert get_instrument_profile(prof.profile_id) is prof


def test_two_axis_composition_crude_oil_future_swap_and_option() -> None:
    # Same commodity profile (crude_oil) composed cleanly with future, swap, and option
    # without needing CrudeOilFutureSpecification / CrudeOilSwapSpecification / CrudeOilOptionSpecification
    crude_future = compose_profiles("crude_oil", "future").compose(
        specification_id="CUSTOM.CRUDE.FUT.1",
        version="1.0.0",
        product_id="CRUDE_FUT",
        commodity_id="CRUDE_OIL",
        name="Custom Cash-Settled Crude Oil Future",
        market_type=MarketType.EXCHANGE,
        settlement_type=SettlementType.CASH,
        venue_id="CUSTOM_EX",
        quotation={"currency": "USD", "unit": "bbl", "tick_size": "0.01"},
        quantity={"lot_size": 1000, "unit": "bbl"},
        lifecycle={"listing_cycle": "monthly", "expiry": "last_trading_day"},
        pricing={"benchmark_id": "CUSTOM.BRENT.INDEX"},
        settlement={"settlement_type": "cash"},
    )
    assert crude_future.instrument_type is InstrumentType.FUTURE
    assert crude_future.commodity_sector is CommoditySector.ENERGY
    assert crude_future.parameters["commodity_profile_id"] == "ENERGY.CRUDE_OIL"
    assert crude_future.parameters["instrument_profile_id"] == "INSTRUMENT.FUTURE"

    # Missing tick_size on a future is rejected by INSTRUMENT.FUTURE
    with pytest.raises(ValueError, match="requires extension attribute 'tick_size'"):
        compose_profiles("crude_oil", "future").compose(
            specification_id="CUSTOM.CRUDE.FUT.BAD",
            version="1.0.0",
            product_id="CRUDE_FUT",
            commodity_id="CRUDE_OIL",
            name="Incomplete Future",
            market_type=MarketType.EXCHANGE,
            settlement_type=SettlementType.CASH,
            venue_id="CUSTOM_EX",
            quotation={"currency": "USD", "unit": "bbl"},
            quantity={"lot_size": 1000, "unit": "bbl"},
            lifecycle={"listing_cycle": "monthly", "expiry": "last_trading_day"},
            pricing={"benchmark_id": "CUSTOM.BRENT.INDEX"},
            settlement={"settlement_type": "cash"},
        )

    # Crude oil x Swap (OTC cash-settled)
    crude_swap = compose_profiles("crude_oil", "swap").compose(
        specification_id="CUSTOM.CRUDE.SWAP.1",
        version="1.0.0",
        product_id="CRUDE_SWAP",
        commodity_id="CRUDE_OIL",
        name="Custom Crude Oil Fixed-Float Swap",
        market_type=MarketType.OTC,
        settlement_type=SettlementType.CASH,
        quotation={"currency": "USD", "unit": "bbl"},
        quantity={"lot_size": 1000, "unit": "bbl"},
        lifecycle={"expiry": "monthly"},
        pricing=PricingSpecification(
            pricing_method=PricingMethod.FLOATING_PRICE,
            currency="USD",
            quotation_unit="bbl",
            floating=FloatingPriceSpecification(
                benchmark_id="CUSTOM.DATED.BRENT",
                fixing_period=PricingPeriodSpecification(anchor=PricingPeriodAnchor.CONTRACT_MONTH),
            ),
        ),
        settlement={"settlement_type": "cash", "payment_frequency": "monthly"},
    )
    assert crude_swap.instrument_type is InstrumentType.SWAP

    # Crude oil x Option
    crude_opt = compose_profiles("crude_oil", "option").compose(
        specification_id="CUSTOM.CRUDE.OPT.1",
        version="1.0.0",
        product_id="CRUDE_OPT",
        commodity_id="CRUDE_OIL",
        name="Custom Crude Oil Option",
        market_type=MarketType.EXCHANGE,
        settlement_type=SettlementType.CASH,
        underlying={"benchmark_id": "CUSTOM.BRENT.INDEX"},
        quotation={"currency": "USD", "unit": "bbl", "strike_quotation": "USD/bbl"},
        quantity={"lot_size": 1000, "unit": "bbl"},
        lifecycle={"expiry": "monthly", "exercise_style": "european"},
        settlement={"settlement_type": "cash", "exercise_outcome": "cash_payment"},
    )
    assert crude_opt.instrument_type is InstrumentType.OPTION


def test_specialised_instrument_profiles_and_compatibility_matrix() -> None:
    # Composition matrix incompatibility: Weather cannot compose with Spot or Physical
    with pytest.raises(ValueError, match="incompatible"):
        compose_profiles("weather", "spot")
    with pytest.raises(ValueError, match="incompatible"):
        compose_profiles("weather", "physical")

    # Weather x Weather (cash-settled HDD swap)
    wx = compose_profiles("weather", "weather").compose(
        specification_id="CUSTOM.WX.1",
        version="1.0.0",
        product_id="WX_HDD",
        commodity_id="WEATHER_TEMP",
        name="Custom London HDD Contract",
        market_type=MarketType.OTC,
        settlement_type=SettlementType.CASH,
        quotation={"currency": "USD", "unit": "index_point"},
        underlying={"station": "EGLL", "observation_index": "HDD"},
        quantity={"index_multiplier": 20},
        lifecycle={"observation_period": "2027-01"},
        pricing={"period": "2027-01"},
        settlement={"settlement_type": "cash"},
    )
    assert wx.commodity_sector is CommoditySector.WEATHER

    # Natural gas x Storage (using ContractualSpecification + StorageRightsSpecification)
    storage_spec = compose_profiles("natural_gas", "storage").compose(
        specification_id="CUSTOM.GAS.STOR.1",
        version="1.0.0",
        product_id="GAS_STOR",
        commodity_id="NATURAL_GAS",
        name="Custom Underground Gas Storage Contract",
        market_type=MarketType.OTC,
        settlement_type=SettlementType.CASH,
        quotation={"currency": "EUR", "unit": "MWh"},
        quantity={"lot_size": 500000, "unit": "MWh"},
        lifecycle={"expiry": "annual"},
        pricing={"benchmark_id": "TTF_DA"},
        settlement={"settlement_type": "cash"},
        contractual=ContractualSpecification(
            storage_rights=StorageRightsSpecification(
                facility_id="UGS_1",
                facility_type=StorageFacilityType.SALT_CAVERN,
                storage_capacity=Decimal("500000"),
                capacity_unit="MWh",
                injection_capacity=Decimal("5000"),
                withdrawal_capacity=Decimal("8000"),
                rate_unit="MWh/day",
            )
        ),
    )
    assert storage_spec.instrument_type is InstrumentType.CUSTOM

    # Natural gas x Capacity
    cap_spec = compose_profiles("natural_gas", "capacity").compose(
        specification_id="CUSTOM.GAS.CAP.1",
        version="1.0.0",
        product_id="GAS_CAP",
        commodity_id="NATURAL_GAS",
        name="Custom Pipeline Firm Capacity Contract",
        market_type=MarketType.OTC,
        settlement_type=SettlementType.CASH,
        quotation={"currency": "EUR", "unit": "MWh"},
        quantity={"lot_size": 4000, "unit": "MWh/day"},
        lifecycle={"delivery_period": "2027-Q1"},
        pricing={"benchmark_id": "TTF_MA"},
        settlement={"settlement_type": "cash"},
        contractual=ContractualSpecification(
            capacity_rights=CapacityRightsSpecification(
                capacity_type=CapacityType.PIPELINE,
                reserved_capacity=Decimal("4000"),
                capacity_unit="MWh/day",
                firmness=CapacityFirmness.FIRM,
                entry_point_id="ENTRY_A",
                exit_point_id="EXIT_B",
            )
        ),
    )
    assert cap_spec.parameters["instrument_profile_id"] == "INSTRUMENT.CAPACITY"

    # Dry bulk x Freight
    ffa = compose_profiles("dry_bulk", "freight").compose(
        specification_id="CUSTOM.FFA.C5TC",
        version="1.0.0",
        product_id="C5TC_FFA",
        commodity_id="DRY_BULK_FREIGHT",
        name="Custom Capesize Time-Charter FFA",
        market_type=MarketType.OTC,
        settlement_type=SettlementType.CASH,
        underlying={"vessel_class": "Capesize", "route": "C5TC"},
        quotation={"currency": "USD", "unit": "day", "charter_basis": "time_charter_usd_per_day"},
        quantity={"lot_size": 1, "unit": "day"},
        lifecycle={"expiry": "monthly"},
        pricing={"benchmark_id": "BALTIC_C5TC"},
        settlement={"settlement_type": "cash"},
    )
    assert ffa.commodity_sector is CommoditySector.FREIGHT

    # Carbon allowances x Entitlement
    eua = compose_profiles("carbon_allowances", "entitlement").compose(
        specification_id="CUSTOM.EUA.SPOT",
        version="1.0.0",
        product_id="EUA_SPOT",
        commodity_id="CARBON_ALLOWANCE",
        name="Custom Carbon Allowance Registry Spot",
        market_type=MarketType.EXCHANGE,
        settlement_type=SettlementType.PHYSICAL,
        quotation={"currency": "EUR", "unit": "tonne"},
        quantity={"lot_size": 1000, "unit": "tonne"},
        lifecycle={"expiry": "spot"},
        delivery={"registry": "UNION_REGISTRY", "transfer_mechanism": "registry_transfer"},
        regulatory={"scheme": "EU_ETS", "vintage": 2027, "eligibility": "PHASE_4"},
        settlement={"settlement_type": "physical"},
    )
    assert eua.commodity_sector is CommoditySector.ENVIRONMENTAL
