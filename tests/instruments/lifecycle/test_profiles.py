"""Tests for Section 24 — Lifecycle profiles (commodex.instruments.lifecycle.profiles)."""

from __future__ import annotations

from datetime import date

import pytest

from commodex.core.conventions.settlement.enums import SettlementMethod
from commodex.instruments.lifecycle.base import InstrumentLifecycle
from commodex.instruments.lifecycle.enums import (
    LifecycleEventCategory,
    LifecycleEventStatus,
    LifecycleEventType,
)
from commodex.instruments.lifecycle.profiles import (
    ALL_COMMODITY_LIFECYCLE_PROFILES,
    ALL_INSTRUMENT_LIFECYCLE_PROFILES,
    CHEMICALS_LIFECYCLE_PROFILE,
    CONCENTRATES_LIFECYCLE_PROFILE,
    CRUDE_OIL_LIFECYCLE_PROFILE,
    DEFAULT_LIFECYCLE_PROFILE_REGISTRY,
    ENTITLEMENT_LIFECYCLE_PROFILE,
    ENVIRONMENTAL_LIFECYCLE_PROFILE,
    FORWARD_LIFECYCLE_PROFILE,
    FREIGHT_LIFECYCLE_PROFILE,
    FUTURES_LIFECYCLE_PROFILE,
    LNG_LIFECYCLE_PROFILE,
    METALS_LIFECYCLE_PROFILE,
    NATURAL_GAS_LIFECYCLE_PROFILE,
    NUCLEAR_LIFECYCLE_PROFILE,
    OPTION_LIFECYCLE_PROFILE,
    PHYSICAL_LIFECYCLE_PROFILE,
    POWER_LIFECYCLE_PROFILE,
    SPOT_LIFECYCLE_PROFILE,
    STORAGE_LIFECYCLE_PROFILE,
    SWAP_LIFECYCLE_PROFILE,
    WEATHER_LIFECYCLE_PROFILE,
    AGRICULTURE_LIFECYCLE_PROFILE,
    DependencyRule,
    LifecyclePattern,
    OperationalMilestoneSpec,
    build_default_lifecycle_profile_registry,
    compose_lifecycle_profile,
    create_custom_commodity_profile,
)
from commodex.instruments.lifecycle.types import LifecycleEvent


def test_section_24_1_and_24_2_all_instrument_profiles_and_representative_patterns() -> None:
    """Verify all 12 instrument profiles, 15 commodity profiles, and all 13 representative patterns."""
    reg = build_default_lifecycle_profile_registry()
    assert len(ALL_INSTRUMENT_LIFECYCLE_PROFILES) == 12
    assert len(ALL_COMMODITY_LIFECYCLE_PROFILES) == 15
    assert len(reg.list_instrument_profiles()) == 12
    assert len(reg.list_commodity_profiles()) == 15
    assert DEFAULT_LIFECYCLE_PROFILE_REGISTRY.contains("PROFILE.INST.FUTURES")

    # Verify all 13 representative lifecycle patterns from Section 24.2 exist and are configurable
    assert FUTURES_LIFECYCLE_PROFILE.get_pattern("cash_settled_future") is not None
    assert FUTURES_LIFECYCLE_PROFILE.get_pattern("physical_future") is not None
    assert FORWARD_LIFECYCLE_PROFILE.get_pattern("otc_forward") is not None
    assert SWAP_LIFECYCLE_PROFILE.get_pattern("commodity_swap") is not None
    assert OPTION_LIFECYCLE_PROFILE.get_pattern("futures_option") is not None
    assert PHYSICAL_LIFECYCLE_PROFILE.get_pattern("physical_cargo") is not None
    assert POWER_LIFECYCLE_PROFILE.get_pattern("power_contract") is not None
    assert PHYSICAL_LIFECYCLE_PROFILE.get_pattern("gas_swing_contract") is not None
    assert ENTITLEMENT_LIFECYCLE_PROFILE.get_pattern("carbon_entitlement") is not None
    assert FREIGHT_LIFECYCLE_PROFILE.get_pattern("freight_derivative") is not None
    assert WEATHER_LIFECYCLE_PROFILE.get_pattern("weather_derivative") is not None
    assert CONCENTRATES_LIFECYCLE_PROFILE.get_pattern("concentrate_shipment") is not None
    assert STORAGE_LIFECYCLE_PROFILE.get_pattern("storage_contract") is not None


def test_section_24_3_all_commodity_sector_operational_milestones_and_custom_markets() -> None:
    """Verify specialised operational milestone coverage across all 12 Section 24.3 sectors."""
    assert CRUDE_OIL_LIFECYCLE_PROFILE.get_milestone("pipeline_transfer") is not None
    assert CRUDE_OIL_LIFECYCLE_PROFILE.get_milestone("cargo_loading") is not None
    assert CRUDE_OIL_LIFECYCLE_PROFILE.get_milestone("delivery_election") is not None

    assert NATURAL_GAS_LIFECYCLE_PROFILE.get_milestone("gas_nomination") is not None
    assert NATURAL_GAS_LIFECYCLE_PROFILE.get_milestone("gas_renomination") is not None
    assert NATURAL_GAS_LIFECYCLE_PROFILE.get_milestone("tso_allocation") is not None
    assert NATURAL_GAS_LIFECYCLE_PROFILE.get_milestone("gas_imbalance") is not None

    assert LNG_LIFECYCLE_PROFILE.get_milestone("cargo_delivery_window") is not None
    assert LNG_LIFECYCLE_PROFILE.get_milestone("terminal_operations") is not None
    assert LNG_LIFECYCLE_PROFILE.get_milestone("energy_quantity_confirmation") is not None

    assert POWER_LIFECYCLE_PROFILE.get_milestone("continuous_interval_delivery") is not None
    assert POWER_LIFECYCLE_PROFILE.get_milestone("grid_metering") is not None

    assert METALS_LIFECYCLE_PROFILE.get_milestone("prompt_date_resolution") is not None
    assert METALS_LIFECYCLE_PROFILE.get_milestone("warrant_transfer") is not None
    assert METALS_LIFECYCLE_PROFILE.get_milestone("metal_title_transfer") is not None

    assert AGRICULTURE_LIFECYCLE_PROFILE.get_milestone("agricultural_grading_inspection") is not None
    assert AGRICULTURE_LIFECYCLE_PROFILE.get_milestone("warehouse_receipt_transfer") is not None

    assert ENVIRONMENTAL_LIFECYCLE_PROFILE.get_milestone("registry_transfer") is not None
    assert ENVIRONMENTAL_LIFECYCLE_PROFILE.get_milestone("scheme_eligibility_verification") is not None

    assert FREIGHT_LIFECYCLE_PROFILE.get_milestone("laycan_window") is not None
    assert FREIGHT_LIFECYCLE_PROFILE.get_milestone("voyage_completion") is not None

    assert WEATHER_LIFECYCLE_PROFILE.get_milestone("weather_observation_period") is not None
    assert WEATHER_LIFECYCLE_PROFILE.get_milestone("weather_index_finalisation") is not None

    assert NUCLEAR_LIFECYCLE_PROFILE.get_milestone("converter_book_transfer") is not None
    assert CHEMICALS_LIFECYCLE_PROFILE.get_milestone("batch_delivery") is not None
    assert CHEMICALS_LIFECYCLE_PROFILE.get_milestone("chemical_sampling") is not None
    assert CHEMICALS_LIFECYCLE_PROFILE.get_milestone("chemical_invoice_adjustment") is not None

    # Specialised physical market with user-defined operational event
    custom_water = create_custom_commodity_profile(
        profile_id="PROFILE.COMM.WATER.CUSTOM",
        name="Water Allocation Rights",
        commodity_group="water",
        operational_milestones=(
            OperationalMilestoneSpec(
                milestone_code="aquifer_release_confirmation",
                category=LifecycleEventCategory.DELIVERY,
                mapped_event_type=LifecycleEventType.DELIVERY_END,
                description="Irrigation district reservoir release confirmation",
            ),
        ),
    )
    assert custom_water.get_milestone("aquifer_release_confirmation") is not None


def test_two_axis_composition_validation_settlement_filtering_and_cycle_detection() -> None:
    """Verify two-axis composition, cash vs physical filtering, custom patterns, and cycle guards."""
    reg = build_default_lifecycle_profile_registry()

    # 1. Cash-settled crude oil future omits physical delivery requirements while keeping delivery election
    cash_brent = reg.compose_by_id(
        "PROFILE.INST.FUTURES",
        "PROFILE.COMM.CRUDE_OIL",
        settlement_method=SettlementMethod.CASH,
    )
    assert cash_brent.supports_physical_delivery is False
    assert cash_brent.supports_cash_settlement is True
    assert cash_brent.get_milestone("delivery_election") is not None
    assert LifecycleEventType.FIRST_DELIVERY not in cash_brent.event_types
    assert cash_brent.is_transition_permitted("listed", "trading", trigger_event=LifecycleEventType.FIRST_TRADE)

    # 2. Physical copper concentrate contract supports provisional pricing, assays, and true-up
    phys_conc = compose_lifecycle_profile(
        PHYSICAL_LIFECYCLE_PROFILE,
        CONCENTRATES_LIFECYCLE_PROFILE,
        settlement_method=SettlementMethod.PHYSICAL,
        custom_pattern=LifecyclePattern(
            pattern_id="custom_conc",
            name="Bespoke Concentrate Flow",
            stages=(
                LifecycleEventType.CONTRACT_FORMATION,
                LifecycleEventType.DELIVERY_START,
                LifecycleEventType.PROVISIONAL_INVOICE,
                LifecycleEventType.FINAL_INVOICE,
                LifecycleEventType.TRUE_UP,
            ),
        ),
    )
    assert phys_conc.supports_provisional_pricing is True
    assert phys_conc.get_pattern().pattern_id == "custom_conc"  # type: ignore[union-attr]
    assert phys_conc.get_milestone("final_umpire_assay") is not None

    # Validate an actual InstrumentLifecycle against the composed profile
    lc = InstrumentLifecycle(
        lifecycle_id="LC.CONC.1",
        instrument_id="SYNTH.CONC.CU.01",
        events=(
            LifecycleEvent(
                event_id="E1",
                instrument_id="SYNTH.CONC.CU.01",
                event_type=LifecycleEventType.CONTRACT_FORMATION,
                status=LifecycleEventStatus.COMPLETED,
                scheduled_at=date(2027, 1, 10),
                occurred_at=date(2027, 1, 10),
            ),
            LifecycleEvent(
                event_id="E2",
                instrument_id="SYNTH.CONC.CU.01",
                event_type=LifecycleEventType.DELIVERY_START,
                status=LifecycleEventStatus.SCHEDULED,
                scheduled_at=date(2027, 2, 1),
            ),
            LifecycleEvent(
                event_id="E3",
                instrument_id="SYNTH.CONC.CU.01",
                event_type=LifecycleEventType.DELIVERY_END,
                status=LifecycleEventStatus.SCHEDULED,
                scheduled_at=date(2027, 2, 10),
            ),
            LifecycleEvent(
                event_id="E4",
                instrument_id="SYNTH.CONC.CU.01",
                event_type=LifecycleEventType.FINAL_INVOICE,
                status=LifecycleEventStatus.SCHEDULED,
                scheduled_at=date(2027, 3, 1),
            ),
            LifecycleEvent(
                event_id="E5",
                instrument_id="SYNTH.CONC.CU.01",
                event_type=LifecycleEventType.PAYMENT_DUE,
                status=LifecycleEventStatus.SCHEDULED,
                scheduled_at=date(2027, 3, 10),
            ),
        ),
    )
    report = phys_conc.validate_lifecycle(lc, strict_required=True)
    assert report.valid is True
    assert report.errors == ()

    # Incompatible settlement method (PHYSICAL on cash-only swap) rejected
    with pytest.raises(ValueError, match="not supported"):
        compose_lifecycle_profile(
            SWAP_LIFECYCLE_PROFILE,
            NATURAL_GAS_LIFECYCLE_PROFILE,
            settlement_method=SettlementMethod.PHYSICAL,
        )

    # Circular dependency in composed profile rejected
    with pytest.raises(ValueError, match="Circular lifecycle profile dependency"):
        compose_lifecycle_profile(
            SPOT_LIFECYCLE_PROFILE,
            extra_dependencies=(
                DependencyRule(LifecycleEventType.COMPLETION, LifecycleEventType.CONTRACT_FORMATION),
            ),
        )
