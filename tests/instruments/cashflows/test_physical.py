"""Comprehensive unit tests for cashflows/physical/ (Section 8)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from commodex.instruments.cashflows import (
    CashFlowDirection,
    CashFlowType,
    EconomicPurpose,
    EstimatedAmount,
    InvoiceStatus,
    KnownAmount,
    PartyReference,
    PaymentStatus,
)
from commodex.instruments.cashflows.physical import (
    ByproductCreditSpec,
    CapacityChargeKind,
    CapacityFeeSpec,
    CommodityPaymentSpec,
    CreditOrRebateKind,
    DeliveryPaymentSpec,
    DeliveryUnitKind,
    ImbalanceChargeSpec,
    InspectionFeeSpec,
    LocationAdjustmentSpec,
    LossChargeSpec,
    MakeUpEntitlementStatus,
    PhysicalLossKind,
    ProcessingFeeKind,
    ProcessingFeeSpec,
    ProvisionalPaymentSpec,
    QualityAdjustmentFormulaKind,
    QualityAdjustmentRule,
    QualityAdjustmentSpec,
    QualityAttributeKind,
    QualityTierBand,
    QuantityAdjustmentKind,
    QuantityAdjustmentSpec,
    RoyaltyBasis,
    RoyaltyCashFlowSpec,
    ShipOrPaySpec,
    StorageBillingBasis,
    StorageFeeSpec,
    StorageRateTier,
    TakeOrPaySpec,
    ToleranceBandSpec,
    TransportFeeSpec,
    TransportMode,
    TrueUpSpec,
    build_byproduct_credit_cashflow,
    build_capacity_fee_cashflow,
    build_commodity_payment,
    build_delivery_payment,
    build_imbalance_charge_cashflow,
    build_inspection_fee_cashflows,
    build_location_adjustment,
    build_loss_charge_cashflow,
    build_processing_fee_cashflow,
    build_provisional_payment,
    build_quality_adjustment,
    build_quantity_adjustment,
    build_royalty_cashflow,
    build_storage_fee_cashflow,
    build_transport_fee_cashflow,
    build_true_up_cashflow,
    evaluate_delivery_tolerance,
    evaluate_ship_or_pay,
    evaluate_take_or_pay,
    expire_make_up_entitlement,
    utilise_make_up_entitlement,
)

BUYER = PartyReference(party_id="PARTY-BUYER", role="buyer")
SELLER = PartyReference(party_id="PARTY-SELLER", role="seller")
OPERATOR = PartyReference(party_id="PARTY-OPERATOR", role="operator")
SURVEYOR = PartyReference(party_id="PARTY-SURVEYOR", role="inspector")


class TestProvisionalAndTrueUp:
    def test_provisional_900k_to_final_950k_true_up_and_unpaid_reconciliation(self) -> None:
        # Exact Section 8.1 example: 1,000 tonnes @ $900 provisional -> $900,000; final @ $950 -> $950,000; adj = +$50,000
        prov_cf = build_provisional_payment(
            ProvisionalPaymentSpec(
                cashflow_id="CF-PROV-01",
                instrument_id="INST-CARGO-CU-01",
                currency="USD",
                buyer=BUYER,
                seller=SELLER,
                payment_date=date(2026, 4, 10),
                provisional_price=Decimal("900"),
                provisional_quantity=Decimal("1000"),
            ),
            perspective_party=BUYER,
        )
        assert isinstance(prov_cf.amount, EstimatedAmount)
        assert prov_cf.signed_amount == Decimal("-900000")
        assert prov_cf.state is not None
        assert prov_cf.state.invoice_status is InvoiceStatus.PROVISIONAL
        assert prov_cf.state.payment_status is PaymentStatus.UNPAID

        # Case A: Provisional invoice NOT YET PAID (provisional_amount_actually_paid=0)
        tu_unpaid = build_true_up_cashflow(
            TrueUpSpec(
                cashflow_id="CF-TU-01",
                provisional_cashflow=prov_cf,
                final_price=Decimal("950"),
                final_quantity=Decimal("1000"),
                payment_date=date(2026, 5, 10),
                provisional_amount_actually_paid=Decimal("0"),
            ),
            perspective_party=BUYER,
        )
        assert tu_unpaid.provisional_obligation_amount == Decimal("900000")
        assert tu_unpaid.final_obligation_amount == Decimal("950000")
        assert tu_unpaid.incremental_adjustment_signed == Decimal("50000")
        assert tu_unpaid.adjustment_cashflow.signed_amount == Decimal("-50000")
        # Original unpaid provisional balance is NEVER assumed settled!
        assert tu_unpaid.unpaid_provisional_balance == Decimal("900000")
        assert tu_unpaid.total_remaining_cash_payable == Decimal("950000")

        # Case B: Provisional paid ($900,000) and final price drops to $870 -> Seller refunds Buyer $30,000!
        tu_refund = build_true_up_cashflow(
            TrueUpSpec(
                cashflow_id="CF-TU-02",
                provisional_cashflow=prov_cf,
                final_price=Decimal("870"),
                final_quantity=Decimal("1000"),
                payment_date=date(2026, 5, 10),
                provisional_amount_actually_paid=Decimal("900000"),
            ),
            perspective_party=BUYER,
        )
        assert tu_refund.adjustment_cashflow.payer == SELLER
        assert tu_refund.adjustment_cashflow.receiver == BUYER
        assert tu_refund.adjustment_cashflow.signed_amount == Decimal("30000")
        assert tu_refund.total_remaining_cash_payable == Decimal("-30000")


class TestQualityAdjustments:
    def test_contract_supplied_crude_coal_grain_and_concentrate_quality_rules(self) -> None:
        # Crude cargo: 10,000 bbl; API gravity 36.5 vs 35.0 ref (+$0.20 per 0.5 API above 0.5 deadband => +2 steps = +$0.40/bbl)
        # Sulphur 0.8% vs 0.5% ref (lower is better, -$0.50 per 0.1% => -3 steps = -$1.50/bbl)
        # Net per bbl = +0.40 - 1.50 = -1.10/bbl => Seller credits Buyer $11,000!
        crude_q = build_quality_adjustment(
            QualityAdjustmentSpec(
                cashflow_id="CF-QUAL-CRUDE",
                instrument_id="INST-CRUDE-1",
                currency="USD",
                buyer=BUYER,
                seller=SELLER,
                payment_date=date(2026, 5, 15),
                quantity=Decimal("10000"),
                rules=(
                    QualityAdjustmentRule(
                        rule_id="api_gravity",
                        attribute=QualityAttributeKind.CRUDE_API_GRAVITY,
                        formula_kind=QualityAdjustmentFormulaKind.LINEAR_PER_UNIT_STEP,
                        reference_value=Decimal("35.0"),
                        actual_value=Decimal("36.5"),
                        step_size=Decimal("0.5"),
                        deadband_tolerance=Decimal("0.5"),
                        bonus_rate_per_step=Decimal("0.20"),
                        penalty_rate_per_step=Decimal("0.25"),
                        higher_is_better=True,
                    ),
                    QualityAdjustmentRule(
                        rule_id="sulphur",
                        attribute=QualityAttributeKind.CRUDE_SULPHUR,
                        formula_kind=QualityAdjustmentFormulaKind.LINEAR_PER_UNIT_STEP,
                        reference_value=Decimal("0.5"),
                        actual_value=Decimal("0.8"),
                        step_size=Decimal("0.1"),
                        bonus_rate_per_step=Decimal("0"),
                        penalty_rate_per_step=Decimal("0.50"),
                        higher_is_better=False,
                    ),
                ),
            ),
            perspective_party=BUYER,
        )
        assert crude_q.payer == SELLER
        assert crude_q.receiver == BUYER
        assert crude_q.signed_amount == Decimal("11000.00")
        assert len(crude_q.components) == 2

        # Coal calorific/heat content proportional scaling: 5,800 vs 6,000 kcal/kg on $120/t * 50,000t = -$200,000 credit
        coal_q = build_quality_adjustment(
            QualityAdjustmentSpec(
                cashflow_id="CF-QUAL-COAL",
                instrument_id="INST-COAL-1",
                currency="USD",
                buyer=BUYER,
                seller=SELLER,
                payment_date=date(2026, 5, 20),
                quantity=Decimal("50000"),
                rules=(
                    QualityAdjustmentRule(
                        rule_id="ncv_ratio",
                        attribute=QualityAttributeKind.COAL_HEAT_CONTENT,
                        formula_kind=QualityAdjustmentFormulaKind.PROPORTIONAL_RATIO,
                        reference_value=Decimal("6000"),
                        actual_value=Decimal("5800"),
                        base_unit_price=Decimal("120"),
                    ),
                ),
            ),
            perspective_party=BUYER,
        )
        assert coal_q.cashflow_type is CashFlowType.HEAT_CONTENT_ADJUSTMENT
        assert coal_q.signed_amount == Decimal("200000")

        # Grain protein tiered schedule + concentrate payable metal + environmental eligibility threshold
        grain_q = build_quality_adjustment(
            QualityAdjustmentSpec(
                cashflow_id="CF-QUAL-GRAIN",
                instrument_id="INST-WHEAT-1",
                currency="USD",
                buyer=BUYER,
                seller=SELLER,
                payment_date=date(2026, 6, 1),
                quantity=Decimal("1000"),
                rules=(
                    QualityAdjustmentRule(
                        rule_id="protein_tier",
                        attribute=QualityAttributeKind.GRAIN_PROTEIN,
                        formula_kind=QualityAdjustmentFormulaKind.TIERED_SCHEDULE,
                        reference_value=Decimal("12.5"),
                        actual_value=Decimal("13.2"),
                        tiers=(
                            QualityTierBand(lower_bound=Decimal("11.0"), upper_bound=Decimal("12.4"), rate_per_unit=Decimal("-5")),
                            QualityTierBand(lower_bound=Decimal("13.0"), upper_bound=Decimal("14.0"), rate_per_unit=Decimal("8")),
                        ),
                    ),
                    QualityAdjustmentRule(
                        rule_id="sust_elig",
                        attribute=QualityAttributeKind.BIOFUEL_SUSTAINABILITY,
                        formula_kind=QualityAdjustmentFormulaKind.THRESHOLD_LUMP_OR_UNIT,
                        reference_value=Decimal("1"),
                        actual_value=Decimal("0"),
                        higher_is_better=True,
                        threshold_penalty_or_bonus_per_unit=Decimal("-2"),
                    ),
                ),
            ),
            perspective_party=BUYER,
        )
        # (+8 - 2) * 1000 = +6,000 paid by buyer
        assert grain_q.signed_amount == Decimal("-6000")


class TestStorageFees:
    def test_storage_reservation_tiered_holding_free_periods_excess_iw_and_fuel(self) -> None:
        # 5 billing days, 2 free days => 3 chargeable days
        # Inventory = 12,000 vs reserved 10,000 => excess = 2,000
        # Tiered holding: first 10,000 @ $0.10 = $1,000/day, next 2,000 @ $0.15 = $300/day => $1,300/day * 3 = $3,900
        # Excess fee: 2,000 * $0.05 * 3 = $300
        # Fixed reservation = $5,000; Injection 4,000 * $0.25 = $1,000; Withdrawal 2,000 * $0.30 = $600; Fuel = $400
        # Total = 5000 + 3900 + 300 + 1000 + 600 + 400 = $11,200
        cf = build_storage_fee_cashflow(
            StorageFeeSpec(
                cashflow_id="CF-STOR-01",
                instrument_id="INST-GAS-STOR-1",
                currency="USD",
                customer=BUYER,
                operator=OPERATOR,
                payment_date=date(2026, 6, 5),
                billing_basis=StorageBillingBasis.DAILY,
                fixed_reservation_fee=Decimal("5000"),
                average_inventory=Decimal("12000"),
                billing_periods=Decimal("5"),
                free_storage_periods=Decimal("2"),
                tiered_holding_rates=(
                    StorageRateTier(up_to_quantity=Decimal("10000"), rate_per_unit_per_period=Decimal("0.10")),
                    StorageRateTier(up_to_quantity=None, rate_per_unit_per_period=Decimal("0.15")),
                ),
                reserved_capacity_quantity=Decimal("10000"),
                excess_volume_rate_per_unit=Decimal("0.05"),
                injected_quantity=Decimal("4000"),
                injection_fee_per_unit=Decimal("0.25"),
                withdrawn_quantity=Decimal("2000"),
                withdrawal_fee_per_unit=Decimal("0.30"),
                energy_and_fuel_charge=Decimal("400"),
            ),
            perspective_party=BUYER,
        )
        assert cf.cashflow_type is CashFlowType.STORAGE_FEE
        assert cf.economic_purpose is EconomicPurpose.SERVICE_CHARGE
        assert cf.signed_amount == Decimal("-11200.00")
        assert len(cf.components) == 6


class TestTakeOrPayShipOrPayAndMakeUp:
    def test_take_or_pay_shortfall_distinct_makeup_entitlement_utilisation_and_expiry(self) -> None:
        # Min = 100,000, exempt = 10,000, carry_forward = 5,000 => adj_min = 85,000; actual = 65,000 => shortfall = 20,000
        # Shortfall charge = 20,000 * $5 = $100,000
        top = evaluate_take_or_pay(
            TakeOrPaySpec(
                cashflow_id="CF-TOP-2026",
                instrument_id="INST-GSA-1",
                currency="USD",
                buyer=BUYER,
                seller=SELLER,
                determination_date=date(2026, 12, 31),
                payment_date=date(2027, 1, 20),
                minimum_quantity=Decimal("100000"),
                actual_quantity=Decimal("65000"),
                exempt_quantity=Decimal("10000"),
                carry_forward_applied=Decimal("5000"),
                shortfall_price=Decimal("5"),
                grants_make_up_entitlement=True,
                make_up_expiry_date=date(2028, 12, 31),
                quantity_unit="MMBtu",
            ),
            perspective_party=BUYER,
        )
        assert top.adjusted_minimum_quantity == Decimal("85000")
        assert top.shortfall_quantity == Decimal("20000")
        assert top.shortfall_cashflow.cashflow_type is CashFlowType.TAKE_OR_PAY
        assert top.shortfall_cashflow.signed_amount == Decimal("-100000")

        # Distinct non-monetary MakeUpEntitlement granted
        assert top.make_up_entitlement is not None
        ent = top.make_up_entitlement
        assert ent.remaining_quantity == Decimal("20000")
        assert ent.status is MakeUpEntitlementStatus.ACTIVE

        # Later in 2027, buyer utilises 12,000 MMBtu make-up right => generates $60,000 credit cashflow!
        util = utilise_make_up_entitlement(
            ent,
            cashflow_id="CF-MAKEUP-2027",
            utilisation_date=date(2027, 6, 30),
            utilisation_quantity=Decimal("12000"),
            payment_date=date(2027, 7, 20),
            perspective_party=BUYER,
        )
        assert util.updated_entitlement.remaining_quantity == Decimal("8000")
        assert util.updated_entitlement.status is MakeUpEntitlementStatus.PARTIALLY_UTILISED
        assert util.credit_cashflow.cashflow_type is CashFlowType.MAKE_UP
        assert util.credit_cashflow.signed_amount == Decimal("60000")

        # Remaining 8,000 expires unused in 2029
        expired_ent, forfeited = expire_make_up_entitlement(util.updated_entitlement, as_of_date=date(2029, 1, 1))
        assert expired_ent.status is MakeUpEntitlementStatus.EXPIRED
        assert expired_ent.remaining_quantity == Decimal("0")
        assert forfeited == Decimal("8000")

        # Cannot utilise after expiry
        with pytest.raises(ValueError, match="expired"):
            utilise_make_up_entitlement(
                expired_ent,
                cashflow_id="CF-FAIL",
                utilisation_date=date(2029, 2, 1),
                utilisation_quantity=Decimal("100"),
                payment_date=date(2029, 2, 20),
            )

        # Ship-or-pay check
        sop = evaluate_ship_or_pay(
            ShipOrPaySpec(
                cashflow_id="CF-SOP-2026",
                instrument_id="INST-PIPE-1",
                currency="EUR",
                shipper=BUYER,
                carrier=OPERATOR,
                determination_date=date(2026, 12, 31),
                payment_date=date(2027, 1, 15),
                minimum_shipped_quantity=Decimal("50000"),
                actual_shipped_quantity=Decimal("42000"),
                shortfall_tariff=Decimal("2.50"),
            ),
            perspective_party=BUYER,
        )
        assert sop.shortfall_quantity == Decimal("8000")
        assert sop.shortfall_cashflow.signed_amount == Decimal("-20000.00")


class TestRemainingPhysicalModules:
    def test_commodity_delivery_quantity_location_tolerance_logistics_processing_losses_imbalance_royalty_and_credits(self) -> None:
        # Commodity & delivery payments
        comm = build_commodity_payment(
            CommodityPaymentSpec(
                cashflow_id="CF-COMM-1",
                instrument_id="INST-LNG-1",
                currency="USD",
                buyer=BUYER,
                seller=SELLER,
                payment_date=date(2026, 6, 10),
                quantity=Decimal("100000"),
                unit_price=Decimal("12"),
                commodity_id="LNG",
            )
        )
        assert comm.signed_amount == Decimal("-1200000")

        deliv = build_delivery_payment(
            DeliveryPaymentSpec(
                cashflow_id="CF-DELIV-1",
                instrument_id="INST-LNG-1",
                delivery_reference="CARGO-2026-04",
                delivery_unit_kind=DeliveryUnitKind.CARGO,
                currency="USD",
                buyer=BUYER,
                seller=SELLER,
                payment_date=date(2026, 6, 10),
                delivered_quantity=Decimal("98000"),
                unit_price=Decimal("12"),
                physical_obligation_id="PHYS-OBL-LNG-04",
            )
        )
        assert deliv.metadata.attributes["physical_obligation_id"] == "PHYS-OBL-LNG-04"
        assert deliv.signed_amount == Decimal("-1176000")

        # Moisture deduction quantity adjustment: 10,000 wet tonnes @ 10% moisture vs 9,500 ref => -500t * $100 = +$50k credit to buyer
        moist = build_quantity_adjustment(
            QuantityAdjustmentSpec(
                cashflow_id="CF-MOIST-1",
                instrument_id="INST-COAL-1",
                currency="USD",
                buyer=BUYER,
                seller=SELLER,
                payment_date=date(2026, 6, 12),
                kind=QuantityAdjustmentKind.MOISTURE_DEDUCTION,
                reference_quantity=Decimal("9500"),
                actual_quantity=Decimal("10000"),
                moisture_deduction_fraction=Decimal("0.10"),
                adjustment_unit_price=Decimal("100"),
            )
        )
        assert moist.cashflow_type is CashFlowType.MOISTURE_ADJUSTMENT
        assert moist.signed_amount == Decimal("50000.00")

        # Location differential & operational tolerance
        loc = build_location_adjustment(
            LocationAdjustmentSpec(
                cashflow_id="CF-LOC-1",
                instrument_id="INST-GAS-1",
                currency="EUR",
                buyer=BUYER,
                seller=SELLER,
                payment_date=date(2026, 6, 12),
                quantity=Decimal("1000"),
                differential_per_unit=Decimal("-1.50"),
                reference_location_id="TTF",
                actual_location_id="THE",
            )
        )
        assert loc.signed_amount == Decimal("1500.00")

        tol = evaluate_delivery_tolerance(
            ToleranceBandSpec(
                cashflow_id="CF-TOL-1",
                instrument_id="INST-GAS-1",
                currency="EUR",
                buyer=BUYER,
                seller=SELLER,
                payment_date=date(2026, 6, 15),
                contracted_quantity=Decimal("1000"),
                delivered_quantity=Decimal("900"),
                lower_tolerance_fraction=Decimal("0.05"),
                base_unit_price=Decimal("40"),
                shortfall_penalty_per_unit=Decimal("10"),
            )
        )
        # Lower bound = 950 -> shortfall = 50 -> Seller pays Buyer 500 EUR
        assert tol.shortfall_below_tolerance == Decimal("50.00")
        assert tol.cashflow.signed_amount == Decimal("500.00")

        # Capacity, transport, processing TC/RC
        cap = build_capacity_fee_cashflow(
            CapacityFeeSpec(
                cashflow_id="CF-CAP-1",
                instrument_id="INST-CAP-1",
                currency="EUR",
                shipper_or_buyer=BUYER,
                operator_or_provider=OPERATOR,
                payment_date=date(2026, 7, 1),
                kind=CapacityChargeKind.RESERVATION,
                billable_capacity=Decimal("50"),
                rate=Decimal("1200"),
                rate_time_basis="EUR/MW/month",
                duration_units=Decimal("3"),
            )
        )
        assert cap.signed_amount == Decimal("-180000")

        trn = build_transport_fee_cashflow(
            TransportFeeSpec(
                cashflow_id="CF-TRN-1",
                instrument_id="INST-PIPE-1",
                currency="USD",
                shipper=BUYER,
                carrier=OPERATOR,
                payment_date=date(2026, 7, 1),
                mode=TransportMode.PIPELINE,
                fixed_tariff=Decimal("10000"),
                throughput_quantity=Decimal("5000"),
                variable_tariff_per_unit=Decimal("1.20"),
                fuel_surcharge=Decimal("500"),
            )
        )
        assert trn.signed_amount == Decimal("-16500.00")

        proc = build_processing_fee_cashflow(
            ProcessingFeeSpec(
                cashflow_id="CF-PROC-1",
                instrument_id="INST-SMELT-1",
                currency="USD",
                customer=SELLER,
                processor=OPERATOR,
                payment_date=date(2026, 7, 5),
                kind=ProcessingFeeKind.CONCENTRATE_TC_RC,
                dry_feed_quantity=Decimal("1000"),
                treatment_charge_per_unit=Decimal("80"),
                payable_output_quantity=Decimal("500000"),
                refining_charge_per_unit=Decimal("0.08"),
            )
        )
        # TC 80,000 + RC 40,000 = 120,000 USD
        assert proc.signed_amount == Decimal("-120000.00")

        # Losses (boil-off above 0.5% allowance), imbalance (short), inspection 50/50 split, NSR royalty, byproduct credit
        loss = build_loss_charge_cashflow(
            LossChargeSpec(
                cashflow_id="CF-LOSS-1",
                instrument_id="INST-LNG-1",
                currency="USD",
                liable_party=OPERATOR,
                claimant=BUYER,
                payment_date=date(2026, 7, 10),
                kind=PhysicalLossKind.BOIL_OFF,
                reference_quantity=Decimal("100000"),
                observed_loss_quantity=Decimal("800"),
                allowance_fraction=Decimal("0.005"),  # 500 allowed -> 300 excess
                valuation_unit_price=Decimal("15"),
            )
        )
        assert loss.chargeable_excess_loss == Decimal("300.000")
        assert loss.cashflow.signed_amount == Decimal("-4500.000")

        imb = build_imbalance_charge_cashflow(
            ImbalanceChargeSpec(
                cashflow_id="CF-IMB-1",
                instrument_id="INST-PWR-BAL",
                currency="EUR",
                shipper_or_brp=BUYER,
                system_operator=OPERATOR,
                payment_date=date(2026, 7, 15),
                scheduled_quantity=Decimal("100"),
                actual_quantity=Decimal("85"),
                short_imbalance_price=Decimal("90"),
                long_imbalance_price=Decimal("40"),
            )
        )
        assert imb.billable_imbalance_quantity == Decimal("-15")
        assert imb.cashflow.signed_amount == Decimal("-1350")

        insp_flows = build_inspection_fee_cashflows(
            InspectionFeeSpec(
                cashflow_id_prefix="CF-INSP",
                instrument_id="INST-CARGO-1",
                currency="USD",
                inspector=SURVEYOR,
                buyer=BUYER,
                seller=SELLER,
                payment_date=date(2026, 7, 15),
                total_fee=Decimal("4000"),
                buyer_share=Decimal("0.50"),
            )
        )
        assert len(insp_flows) == 2
        assert insp_flows[0].amount.value == Decimal("2000.00")
        assert insp_flows[1].amount.value == Decimal("2000.00")

        roy = build_royalty_cashflow(
            RoyaltyCashFlowSpec(
                cashflow_id="CF-ROY-1",
                instrument_id="INST-MINE-1",
                currency="USD",
                producer=SELLER,
                royalty_holder=BUYER,
                payment_date=date(2026, 7, 20),
                basis=RoyaltyBasis.NET_SMELTER_RETURN,
                gross_revenue=Decimal("1000000"),
                allowable_deductions=Decimal("100000"),
                royalty_percentage=Decimal("0.02"),
            )
        )
        assert roy.signed_amount == Decimal("-18000.00")

        byp = build_byproduct_credit_cashflow(
            ByproductCreditSpec(
                cashflow_id="CF-BYP-1",
                instrument_id="INST-CONC-1",
                currency="USD",
                credit_payer=BUYER,
                credit_receiver=SELLER,
                payment_date=date(2026, 7, 20),
                kind=CreditOrRebateKind.BYPRODUCT_CREDIT,
                payable_quantity=Decimal("100"),
                unit_credit_price=Decimal("2500"),
                refining_deduction_per_unit=Decimal("10"),
                byproduct_commodity_id="GOLD",
            )
        )
        assert isinstance(byp.amount, KnownAmount)
        assert byp.signed_amount == Decimal("249000")
