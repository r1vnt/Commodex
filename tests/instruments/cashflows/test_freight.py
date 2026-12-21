"""Comprehensive unit tests for cashflows/freight/ (Section 10)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from commodex.instruments.cashflows import (
    CashFlowType,
    CurrencyCode,
    CurrencyConversion,
    EconomicPurpose,
    PartyReference,
)
from commodex.instruments.cashflows.freight import (
    BunkerAdjustmentSpec,
    BunkerClauseKind,
    CharterHirePeriodSpec,
    CharterHireSpec,
    CostShareAllocation,
    DeadfreightSpec,
    DemurrageSpec,
    DespatchSpec,
    FreightChargeSpec,
    FreightContractKind,
    FreightPricingBasis,
    OffHireDeduction,
    PortChargeKind,
    PortChargeLine,
    PortChargesSpec,
    PortLaytimeUsage,
    build_bunker_adjustment_cashflow,
    build_charter_hire_cashflows,
    build_deadfreight_cashflow,
    build_demurrage_cashflows,
    build_despatch_cashflow,
    build_freight_charge_cashflows,
    build_port_charge_cashflows,
)

CHARTERER = PartyReference(party_id="PARTY-CHARTERER", role="charterer")
CO_SHIPPER = PartyReference(party_id="PARTY-COSHIPPER", role="shipper")
OWNER = PartyReference(party_id="PARTY-OWNER", role="owner")


class TestFreightChargesAndCharterHire:
    def test_voyage_worldscale_distance_rail_multicurrency_and_shared_cargo_freight(self) -> None:
        # 1. Per-tonne COA with multiple load/discharge ports and shared cargo 60/40 split
        shared = build_freight_charge_cashflows(
            FreightChargeSpec(
                cashflow_id_prefix="FRT-COA",
                instrument_id="INST-COA-1",
                currency="USD",
                charterer_or_shipper=CHARTERER,
                carrier_or_owner=OWNER,
                payment_date=date(2026, 6, 15),
                contract_kind=FreightContractKind.CONTRACT_OF_AFFREIGHTMENT,
                pricing_basis=FreightPricingBasis.PER_TONNE,
                cargo_quantity=Decimal("50000"),
                freight_rate=Decimal("22.50"),
                loading_locations=("PORT-A", "PORT-B"),
                discharge_locations=("PORT-C", "PORT-D"),
                shared_allocations=(
                    CostShareAllocation(party=CHARTERER, share_fraction=Decimal("0.60")),
                    CostShareAllocation(party=CO_SHIPPER, share_fraction=Decimal("0.40")),
                ),
            )
        )
        # Total = 1,125,000 USD -> 675,000 + 450,000
        assert len(shared) == 2
        assert shared[0].amount.value == Decimal("675000.00")
        assert shared[1].amount.value == Decimal("450000.00")
        assert shared[0].metadata.attributes["loading_locations"] == ("PORT-A", "PORT-B")

        # 2. Worldscale tanker voyage (100,000t * $15 flat * WS 80 / 100 = $1,200,000) settled in EUR via FX
        (ws_cf,) = build_freight_charge_cashflows(
            FreightChargeSpec(
                cashflow_id_prefix="FRT-WS",
                instrument_id="INST-VOY-1",
                currency="USD",
                charterer_or_shipper=CHARTERER,
                carrier_or_owner=OWNER,
                payment_date=date(2026, 6, 20),
                contract_kind=FreightContractKind.VOYAGE_CHARTER,
                pricing_basis=FreightPricingBasis.WORLDSCALE,
                cargo_quantity=Decimal("100000"),
                worldscale_flat_rate=Decimal("15"),
                worldscale_points=Decimal("80"),
                settlement_currency="EUR",
                fx_conversion=CurrencyConversion(
                    source_currency=CurrencyCode("USD"),
                    target_currency=CurrencyCode("EUR"),
                    rate=Decimal("0.90"),
                ),
            ),
            perspective_party=CHARTERER,
        )
        assert ws_cf.currency == CurrencyCode("EUR")
        assert ws_cf.signed_amount == Decimal("-1080000.00")

        # 3. Distance-linked rail transportation
        (rail_cf,) = build_freight_charge_cashflows(
            FreightChargeSpec(
                cashflow_id_prefix="FRT-RAIL",
                instrument_id="INST-RAIL-1",
                currency="USD",
                charterer_or_shipper=CHARTERER,
                carrier_or_owner=OWNER,
                payment_date=date(2026, 6, 25),
                contract_kind=FreightContractKind.RAIL_TRANSPORT,
                pricing_basis=FreightPricingBasis.DISTANCE_LINKED,
                cargo_quantity=Decimal("1000"),
                distance=Decimal("500"),
                distance_rate=Decimal("0.04"),
            ),
            perspective_party=CHARTERER,
        )
        assert rail_cf.cashflow_type is CashFlowType.TRANSPORT_FEE
        assert rail_cf.signed_amount == Decimal("-20000.00")

    def test_time_charter_hire_advance_commission_and_off_hire_refund(self) -> None:
        # 15 days * $20,000/day = $300,000; 2.5% address commission => net advance = $292,500
        # Period 2: off-hire 3 days ($60,000) after $292,500 advance already paid => net = 240,000 * 0.975 = $234,000
        # Refund owed by owner to charterer = $292,500 - $234,000 = +$58,500!
        flows = build_charter_hire_cashflows(
            CharterHireSpec(
                cashflow_id_prefix="TC-HIRE",
                instrument_id="INST-TC-1",
                currency="USD",
                charterer=CHARTERER,
                owner=OWNER,
                daily_hire_rate=Decimal("20000"),
                address_commission_fraction=Decimal("0.025"),
                periods=(
                    CharterHirePeriodSpec(
                        period_id="P1-ADV",
                        period_start=date(2026, 5, 1),
                        period_end=date(2026, 5, 15),
                        hire_days=Decimal("15"),
                        payment_date=date(2026, 5, 1),
                        paid_in_advance=True,
                    ),
                    CharterHirePeriodSpec(
                        period_id="P1-OFFHIRE-ADJ",
                        period_start=date(2026, 5, 1),
                        period_end=date(2026, 5, 15),
                        hire_days=Decimal("15"),
                        payment_date=date(2026, 5, 20),
                        off_hire_deductions=(
                            OffHireDeduction(event_id="OH-1", off_hire_days=Decimal("3"), reason="engine_breakdown"),
                        ),
                        prior_advance_hire_paid=Decimal("292500"),
                    ),
                ),
            ),
            perspective_party=CHARTERER,
        )
        assert flows[0].cashflow_type is CashFlowType.CHARTER_HIRE
        assert flows[0].signed_amount == Decimal("-292500.000")
        assert flows[1].cashflow_type is CashFlowType.ADJUSTMENT
        assert flows[1].payer == OWNER
        assert flows[1].receiver == CHARTERER
        assert flows[1].signed_amount == Decimal("58500.000")


class TestDemurrageDespatchDeadfreightBunkersAndPorts:
    def test_demurrage_formula_and_reversible_vs_nonreversible_laytime(self) -> None:
        # Scalar formula: max(5.5 - 3.0, 0) * $40,000/day = $100,000
        res = build_demurrage_cashflows(
            DemurrageSpec(
                cashflow_id_prefix="DEM-1",
                instrument_id="INST-VOY-2",
                currency="USD",
                charterer=CHARTERER,
                owner=OWNER,
                payment_date=date(2026, 7, 10),
                demurrage_rate=Decimal("40000"),
                time_used=Decimal("5.5"),
                time_allowed=Decimal("3.0"),
            ),
            perspective_party=CHARTERER,
        )
        assert res.excess_laytime == Decimal("2.5")
        assert res.total_demurrage_amount == Decimal("100000.0")
        assert res.cashflows[0].cashflow_type is CashFlowType.DEMURRAGE
        assert res.cashflows[0].signed_amount == Decimal("-100000.0")

        # Multi-port: Load saved 1 day (2 used vs 3 allowed), Discharge overran 2 days (5 used vs 3 allowed)
        # Reversible: net excess = 7 - 6 = 1 day ($40,000); Non-reversible: excess = 0 + 2 = 2 days ($80,000)
        ports = (
            PortLaytimeUsage(port_location_id="LOAD-1", time_used=Decimal("2"), time_allowed=Decimal("3")),
            PortLaytimeUsage(port_location_id="DISCH-1", time_used=Decimal("5"), time_allowed=Decimal("3")),
        )
        rev = build_demurrage_cashflows(
            DemurrageSpec(
                cashflow_id_prefix="DEM-REV",
                instrument_id="INST-VOY-2",
                currency="USD",
                charterer=CHARTERER,
                owner=OWNER,
                payment_date=date(2026, 7, 10),
                demurrage_rate=Decimal("40000"),
                port_laytimes=ports,
                reversible_laytime=True,
            )
        )
        non_rev = build_demurrage_cashflows(
            DemurrageSpec(
                cashflow_id_prefix="DEM-NONREV",
                instrument_id="INST-VOY-2",
                currency="USD",
                charterer=CHARTERER,
                owner=OWNER,
                payment_date=date(2026, 7, 10),
                demurrage_rate=Decimal("40000"),
                port_laytimes=ports,
                reversible_laytime=False,
            )
        )
        assert rev.total_demurrage_amount == Decimal("40000")
        assert non_rev.total_demurrage_amount == Decimal("80000")

    def test_despatch_deadfreight_bunker_reversal_and_multicurrency_port_charges(self) -> None:
        # Despatch: 1.5 days saved @ half of $40,000 demurrage = $20,000/day -> Owner pays Charterer +$30,000
        desp = build_despatch_cashflow(
            DespatchSpec(
                cashflow_id="DESP-1",
                instrument_id="INST-VOY-3",
                currency="USD",
                charterer=CHARTERER,
                owner=OWNER,
                payment_date=date(2026, 7, 15),
                demurrage_rate=Decimal("40000"),
                despatch_to_demurrage_ratio=Decimal("0.5"),
                time_used=Decimal("2.5"),
                time_allowed=Decimal("4.0"),
            ),
            perspective_party=CHARTERER,
        )
        assert desp.time_saved == Decimal("1.5")
        assert desp.cashflow.cashflow_type is CashFlowType.DESPATCH
        assert desp.cashflow.signed_amount == Decimal("30000.00")

        # Deadfreight: min 50,000t, loaded 46,000t -> 4,000t unused * ($20 - $2 saved expenses) = $72,000
        df = build_deadfreight_cashflow(
            DeadfreightSpec(
                cashflow_id="DF-1",
                instrument_id="INST-VOY-3",
                currency="USD",
                charterer=CHARTERER,
                owner=OWNER,
                payment_date=date(2026, 7, 15),
                minimum_cargo_quantity=Decimal("50000"),
                loaded_cargo_quantity=Decimal("46000"),
                freight_rate_per_unit=Decimal("20"),
                saved_loading_expenses_per_unit=Decimal("2"),
            ),
            perspective_party=CHARTERER,
        )
        assert df.unused_capacity_quantity == Decimal("4000")
        assert df.cashflow.cashflow_type is CashFlowType.DEADFREIGHT
        assert df.cashflow.signed_amount == Decimal("-72000")

        # Bunker fuel adjustment: actual $550 < base $600 on 500t => Owner credits Charterer +$25,000!
        bunk = build_bunker_adjustment_cashflow(
            BunkerAdjustmentSpec(
                cashflow_id="BAF-1",
                instrument_id="INST-VOY-3",
                currency="USD",
                charterer_or_shipper=CHARTERER,
                carrier_or_owner=OWNER,
                payment_date=date(2026, 7, 15),
                clause_kind=BunkerClauseKind.INDEX_DIFFERENTIAL,
                base_bunker_price=Decimal("600"),
                actual_bunker_price=Decimal("550"),
                bunker_quantity_or_factor=Decimal("500"),
            ),
            perspective_party=CHARTERER,
        )
        assert bunk.cashflow_type is CashFlowType.BUNKER_ADJUSTMENT
        assert bunk.payer == OWNER
        assert bunk.receiver == CHARTERER
        assert bunk.signed_amount == Decimal("25000")

        # Multi-port, multi-currency port & canal charges kept separate per currency without FX
        port_flows = build_port_charge_cashflows(
            PortChargesSpec(
                cashflow_id_prefix="PORT-VOY3",
                instrument_id="INST-VOY-3",
                payer=CHARTERER,
                receiver=OWNER,
                payment_date=date(2026, 7, 20),
                lines=(
                    PortChargeLine(
                        line_id="rotterdam_dues",
                        port_location_id="NLRTM",
                        kind=PortChargeKind.PORT_DUES,
                        amount=Decimal("18000"),
                        currency="EUR",
                    ),
                    PortChargeLine(
                        line_id="suez_transit",
                        port_location_id="EGSCN",
                        kind=PortChargeKind.CANAL_TRANSIT,
                        amount=Decimal("250000"),
                        currency="USD",
                    ),
                    PortChargeLine(
                        line_id="singapore_terminal",
                        port_location_id="SGSIN",
                        kind=PortChargeKind.TERMINAL_HANDLING,
                        amount=Decimal("12000"),
                        currency="USD",
                    ),
                ),
            ),
            perspective_party=CHARTERER,
        )
        assert len(port_flows) == 2
        by_ccy = {str(cf.currency): cf for cf in port_flows}
        assert by_ccy["EUR"].signed_amount == Decimal("-18000")
        assert by_ccy["USD"].signed_amount == Decimal("-262000")
        assert by_ccy["USD"].economic_purpose is EconomicPurpose.SERVICE_CHARGE
        assert len(by_ccy["USD"].components) == 2
