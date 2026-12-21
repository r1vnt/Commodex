"""Unit tests verifying all 20 commodity sectors work via generic cashflow types and sector policies."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from commodex.instruments.cashflows import (
    BUILTIN_SECTOR_POLICIES,
    CashFlow,
    CashFlowAmount,
    CashFlowDirection,
    CashFlowId,
    CashFlowType,
    CommoditySector,
    CurrencyCode,
    CustomCashFlowType,
    InstrumentId,
    PartyReference,
    SectorCashFlowPolicy,
    SectorPolicyRegistry,
    get_sector_policy,
    list_sector_policies,
)
from commodex.instruments.cashflows.contractual import (
    ConditionTruth,
    ConditionalCashFlowSpec,
    build_conditional_cashflow,
)
from commodex.instruments.cashflows.physical import (
    CapacityChargeKind,
    CapacityFeeSpec,
    ProcessingFeeKind,
    ProcessingFeeSpec,
    StorageFeeSpec,
    build_capacity_fee_cashflow,
    build_processing_fee_cashflow,
    build_storage_fee_cashflow,
)
from commodex.instruments.cashflows.schedules import PaymentConventionKind, PaymentTrigger

BUYER = PartyReference(party_id="PARTY-BUYER", role="buyer")
SELLER = PartyReference(party_id="PARTY-SELLER", role="seller")


class TestAllTwentyCommoditySectors:
    def test_all_twenty_sectors_have_builtin_policies(self) -> None:
        assert len(CommoditySector) == 20
        assert len(BUILTIN_SECTOR_POLICIES) == 20
        assert len(list_sector_policies()) == 20
        for sector in CommoditySector:
            policy = get_sector_policy(sector)
            assert policy.sector is sector
            assert len(policy.supported_cashflow_types) >= 5
            assert len(policy.typical_triggers) >= 1
            assert len(policy.typical_payment_conventions) >= 1
            assert policy.precision_policy().decimal_places == 2

    @pytest.mark.parametrize(
        ("sector", "cf_type"),
        [
            (CommoditySector.CRUDE_OIL_AND_REFINED_PRODUCTS, CashFlowType.PROVISIONAL_PAYMENT),
            (CommoditySector.NATURAL_GAS_AND_LNG, CashFlowType.TAKE_OR_PAY),
            (CommoditySector.ELECTRICITY, CashFlowType.IMBALANCE_CHARGE),
            (CommoditySector.COAL, CashFlowType.HEAT_CONTENT_ADJUSTMENT),
            (CommoditySector.BASE_METALS, CashFlowType.STORAGE_FEE),
            (CommoditySector.PRECIOUS_METALS, CashFlowType.PROCESSING_FEE),
            (CommoditySector.BATTERY_AND_CRITICAL_MINERALS, CashFlowType.QUALITY_ADJUSTMENT),
            (CommoditySector.AGRICULTURE, CashFlowType.MOISTURE_ADJUSTMENT),
            (CommoditySector.SOFT_COMMODITIES, CashFlowType.INSPECTION_FEE),
            (CommoditySector.LIVESTOCK, CashFlowType.QUANTITY_ADJUSTMENT),
            (CommoditySector.DAIRY, CashFlowType.QUALITY_ADJUSTMENT),
            (CommoditySector.CHEMICALS_AND_FERTILISERS, CashFlowType.HANDLING_FEE),
            (CommoditySector.FORESTRY, CashFlowType.TRANSPORT_FEE),
            (CommoditySector.NUCLEAR_FUELS, CashFlowType.PROCESSING_FEE),
            (CommoditySector.SEAFOOD, CashFlowType.STORAGE_FEE),
            (CommoditySector.WATER, CashFlowType.CAPACITY_RESERVATION),
            (CommoditySector.FREIGHT, CashFlowType.DEMURRAGE),
            (CommoditySector.CARBON_MARKETS, CashFlowType.ALLOWANCE_PAYMENT),
            (CommoditySector.RENEWABLE_ENERGY, CashFlowType.CERTIFICATE_PAYMENT),
            (CommoditySector.WEATHER_MARKETS, CashFlowType.INSURANCE_PAYOUT),
        ],
    )
    def test_generic_cashflow_aligned_with_each_sector_policy(
        self,
        sector: CommoditySector,
        cf_type: CashFlowType,
    ) -> None:
        policy = get_sector_policy(sector)
        meta = policy.apply_to_metadata()
        cf = CashFlow(
            cashflow_id=CashFlowId(f"CF-{sector.value}"),
            instrument_id=InstrumentId(f"INST-{sector.value}"),
            cashflow_type=cf_type,
            amount=CashFlowAmount.known(Decimal("10000"), "USD"),
            currency=CurrencyCode("USD"),
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 6, 15),
            payer=BUYER,
            receiver=SELLER,
            metadata=meta,
        )
        assert policy.check_cashflow_alignment(cf) == ()
        assert cf.metadata.attributes["commodity_sector"] == sector.value
        assert sector.value in cf.metadata.tags

    def test_cross_sector_generic_builders_nuclear_seafood_water_and_weather(self) -> None:
        # Nuclear enrichment service -> generic ProcessingFeeSpec + NUCLEAR_FUELS policy
        nuc_policy = get_sector_policy(CommoditySector.NUCLEAR_FUELS)
        nuc_cf = build_processing_fee_cashflow(
            ProcessingFeeSpec(
                cashflow_id="CF-NUC-SWU",
                instrument_id="INST-NUC-1",
                currency="USD",
                customer=BUYER,
                processor=SELLER,
                payment_date=date(2026, 9, 1),
                kind=ProcessingFeeKind.TOLLING,
                fixed_tolling_fee=Decimal("450000"),
                metadata=nuc_policy.apply_to_metadata(),
            )
        )
        assert nuc_policy.check_cashflow_alignment(nuc_cf) == ()
        assert nuc_cf.signed_amount == Decimal("-450000")

        # Seafood cold-storage -> generic StorageFeeSpec + SEAFOOD policy
        sea_policy = get_sector_policy(CommoditySector.SEAFOOD)
        sea_cf = build_storage_fee_cashflow(
            StorageFeeSpec(
                cashflow_id="CF-SEA-COLD",
                instrument_id="INST-SEA-1",
                currency="USD",
                customer=BUYER,
                operator=SELLER,
                payment_date=date(2026, 7, 15),
                average_inventory=Decimal("200"),
                holding_rate_per_unit_per_period=Decimal("15"),
                energy_and_fuel_charge=Decimal("500"),
                metadata=sea_policy.apply_to_metadata(),
            )
        )
        assert sea_policy.check_cashflow_alignment(sea_cf) == ()
        assert sea_cf.signed_amount == Decimal("-3500")

        # Water extraction capacity -> generic CapacityFeeSpec + WATER policy
        water_policy = get_sector_policy(CommoditySector.WATER)
        water_cf = build_capacity_fee_cashflow(
            CapacityFeeSpec(
                cashflow_id="CF-WATER-CAP",
                instrument_id="INST-WATER-1",
                currency="AUD",
                shipper_or_buyer=BUYER,
                operator_or_provider=SELLER,
                payment_date=date(2026, 8, 1),
                kind=CapacityChargeKind.RESERVATION,
                billable_capacity=Decimal("500"),
                rate=Decimal("12"),
                rate_time_basis="AUD/ML/quarter",
                metadata=water_policy.apply_to_metadata(),
            )
        )
        assert water_policy.check_cashflow_alignment(water_cf) == ()
        assert water_cf.signed_amount == Decimal("-6000")

        # Weather index-triggered payout -> generic ConditionalCashFlowSpec + WEATHER_MARKETS policy
        wx_policy = get_sector_policy(CommoditySector.WEATHER_MARKETS)
        wx_cf = build_conditional_cashflow(
            ConditionalCashFlowSpec(
                cashflow_id="CF-WX-DROUGHT",
                instrument_id="INST-WX-1",
                currency="USD",
                payer=SELLER,
                receiver=BUYER,
                condition_expression="CUMULATIVE_RAINFALL_MM < 120",
                payment_date=date(2026, 10, 15),
                if_true_amount=Decimal("250000"),
                cashflow_type=CashFlowType.INSURANCE_PAYOUT,
                metadata=wx_policy.apply_to_metadata(),
            ),
            condition_truth=ConditionTruth.TRUE,
            perspective_party=BUYER,
        )
        assert wx_policy.check_cashflow_alignment(wx_cf) == ()
        assert wx_cf.signed_amount == Decimal("250000")

    def test_sector_policy_registry_extensibility_and_alignment_diagnostics(self) -> None:
        reg = SectorPolicyRegistry()
        assert reg.contains(CommoditySector.ELECTRICITY) is True
        assert reg.get(CommoditySector.ELECTRICITY).supports_negative_prices is True

        custom_policy = SectorCashFlowPolicy(
            sector="hydrogen_ammonia",
            policy_id="sector:hydrogen_ammonia",
            description="Clean hydrogen and ammonia certification and delivery payments",
            supported_cashflow_types=frozenset({CashFlowType.DELIVERY_PAYMENT, CashFlowType.CERTIFICATE_PAYMENT}),
            typical_triggers=(PaymentTrigger.CERTIFICATE_ISSUANCE_OR_TRANSFER,),
            typical_payment_conventions=(PaymentConventionKind.ON_DELIVERY,),
        )
        reg.register(custom_policy)
        assert reg.get("hydrogen_ammonia") == custom_policy

        # CustomCashFlowType always accepted by any policy; mismatched built-in type emits diagnostic
        custom_cf = CashFlow(
            cashflow_id=CashFlowId("CF-H2-CERT"),
            instrument_id=InstrumentId("INST-H2-1"),
            cashflow_type=CustomCashFlowType(code="rfnb_green_h2_premium"),
            amount=CashFlowAmount.known(Decimal("5000"), "EUR"),
            currency=CurrencyCode("EUR"),
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 11, 1),
        )
        assert custom_policy.check_cashflow_alignment(custom_cf) == ()

        mismatched = CashFlow(
            cashflow_id=CashFlowId("CF-H2-MISMATCH"),
            instrument_id=InstrumentId("INST-H2-1"),
            cashflow_type=CashFlowType.DEMURRAGE,
            amount=CashFlowAmount.known(Decimal("5000"), "EUR"),
            currency=CurrencyCode("EUR"),
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 11, 1),
        )
        assert len(custom_policy.check_cashflow_alignment(mismatched)) == 1
