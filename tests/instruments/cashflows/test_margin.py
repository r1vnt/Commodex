"""Comprehensive unit tests for cashflows/margin/ and canonical variation margin delegation (Section 13)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.cashflows import (
    CashFlowType,
    EconomicPurpose,
    PartyReference,
)
from commodex.instruments.cashflows.derivatives import variation_margin as deriv_vm
from commodex.instruments.cashflows.margin import (
    ClearingArrangementKind,
    CollateralActionKind,
    CollateralAssetKind,
    CollateralInterestSpec,
    CollateralReturnSpec,
    CollateralSegregationKind,
    CollateralSubstitutionSpec,
    CollateralTransferSpec,
    InitialMarginSpec,
    MaintenanceMarginSpec,
    MarginCallStatus,
    MarginSettlementModel,
    MarginTypeKind,
    VariationMarginTransferSpec,
    build_additional_margin_transfer,
    build_collateral_interest,
    build_collateral_return,
    build_collateral_substitution,
    build_independent_amount_transfer,
    build_variation_margin_transfer,
    evaluate_initial_margin,
    evaluate_maintenance_margin,
    issue_margin_call,
)
from commodex.instruments.cashflows.margin import variation_margin as margin_vm

TRADER = PartyReference(party_id="PARTY-TRADER", role="client")
CCP = PartyReference(party_id="CH-CCP", role="clearing_house")
COUNTERPARTY = PartyReference(party_id="PARTY-BANK", role="counterparty")


class TestVariationMarginOwnershipAndStmVsCtm:
    def test_derivatives_variation_margin_reuses_margin_types(self) -> None:
        # Verify single canonical ownership (no duplicate TradeFill / VariationMarginResult classes)
        assert deriv_vm.TradeFill is margin_vm.TradeFill
        assert deriv_vm.VariationMarginResult is margin_vm.VariationMarginResult

    def test_stm_vs_ctm_variation_margin_economic_purpose_and_non_cash_ctm(self) -> None:
        # Settled-to-Market (STM) -> REALISED_DERIVATIVE_SETTLEMENT
        stm = build_variation_margin_transfer(
            VariationMarginTransferSpec(
                transfer_id="VM-STM-1",
                instrument_id="INST-CLEARED-SWP",
                currency="USD",
                party_a=TRADER,
                party_b=CCP,
                determination_date=date(2026, 5, 10),
                payment_or_delivery_date=date(2026, 5, 11),
                signed_variation_for_party_a=Decimal("75000"),
                settlement_model=MarginSettlementModel.SETTLED_TO_MARKET,
                clearing_arrangement=ClearingArrangementKind.CENTRALLY_CLEARED,
            )
        )
        assert stm.cashflow is not None
        assert stm.cashflow.economic_purpose is EconomicPurpose.REALISED_DERIVATIVE_SETTLEMENT
        assert stm.cashflow.signed_amount == Decimal("75000")
        assert stm.non_cash_obligation is None

        # Collateralised-to-Market (CTM) cash -> COLLATERAL_MOVEMENT (not trading profit!)
        ctm_cash = build_variation_margin_transfer(
            VariationMarginTransferSpec(
                transfer_id="VM-CTM-1",
                instrument_id="INST-BILAT-CSA",
                currency="USD",
                party_a=TRADER,
                party_b=COUNTERPARTY,
                determination_date=date(2026, 5, 10),
                payment_or_delivery_date=date(2026, 5, 11),
                signed_variation_for_party_a=Decimal("-40000"),
                settlement_model=MarginSettlementModel.COLLATERALISED_TO_MARKET,
                clearing_arrangement=ClearingArrangementKind.BILATERAL,
                minimum_transfer_amount=Decimal("10000"),
            )
        )
        assert ctm_cash.cashflow is not None
        assert ctm_cash.cashflow.economic_purpose is EconomicPurpose.COLLATERAL_MOVEMENT
        assert ctm_cash.cashflow.signed_amount == Decimal("-40000")

        # Below MTA -> no transfer
        below = build_variation_margin_transfer(
            VariationMarginTransferSpec(
                transfer_id="VM-MTA",
                instrument_id="INST-BILAT-CSA",
                currency="USD",
                party_a=TRADER,
                party_b=COUNTERPARTY,
                determination_date=date(2026, 5, 10),
                payment_or_delivery_date=date(2026, 5, 11),
                signed_variation_for_party_a=Decimal("5000"),
                minimum_transfer_amount=Decimal("10000"),
            )
        )
        assert below.below_mta is True
        assert below.cashflow is None

        # Non-cash CTM collateral (government bonds) -> NonCashCollateralObligation, ZERO cashflow!
        ctm_bond = build_variation_margin_transfer(
            VariationMarginTransferSpec(
                transfer_id="VM-BOND-1",
                instrument_id="INST-BILAT-CSA",
                currency="USD",
                party_a=TRADER,
                party_b=COUNTERPARTY,
                determination_date=date(2026, 5, 10),
                payment_or_delivery_date=date(2026, 5, 11),
                signed_variation_for_party_a=Decimal("-100000"),
                settlement_model=MarginSettlementModel.COLLATERALISED_TO_MARKET,
                asset_kind=CollateralAssetKind.GOVERNMENT_SECURITY,
                asset_identifier="US912828YV68",
                quantity_or_par_value=Decimal("105000"),
            )
        )
        assert ctm_bond.cashflow is None
        assert ctm_bond.non_cash_obligation is not None
        assert ctm_bond.non_cash_obligation.is_non_cash is True
        assert ctm_bond.non_cash_obligation.supplied_collateral_value == Decimal("100000")

        # STM rejects non-cash
        with pytest.raises(ValueError, match="SETTLED_TO_MARKET"):
            VariationMarginTransferSpec(
                transfer_id="VM-BAD",
                instrument_id="INST-1",
                currency="USD",
                party_a=TRADER,
                party_b=CCP,
                determination_date=date(2026, 5, 10),
                payment_or_delivery_date=date(2026, 5, 11),
                signed_variation_for_party_a=Decimal("10000"),
                settlement_model=MarginSettlementModel.SETTLED_TO_MARKET,
                asset_kind=CollateralAssetKind.GOVERNMENT_SECURITY,
            )


class TestInitialMaintenanceReturnsSubstitutionsAndCalls:
    def test_initial_maintenance_independent_additional_and_collateral_interest(self) -> None:
        # Initial margin deficit (cash) -> INITIAL_MARGIN & COLLATERAL_MOVEMENT
        im_post = evaluate_initial_margin(
            InitialMarginSpec(
                transfer_id="IM-POST-1",
                instrument_id="INST-PORTFOLIO-1",
                currency="USD",
                poster=TRADER,
                receiver=CCP,
                payment_or_delivery_date=date(2026, 5, 12),
                required_initial_margin=Decimal("500000"),
                posted_initial_margin=Decimal("350000"),
                segregation=CollateralSegregationKind.SEGREGATED_INDIVIDUAL,
            )
        )
        assert im_post.cashflow is not None
        assert im_post.cashflow.cashflow_type is CashFlowType.INITIAL_MARGIN
        assert im_post.cashflow.economic_purpose is EconomicPurpose.COLLATERAL_MOVEMENT
        assert im_post.cashflow.signed_amount == Decimal("-150000")

        # Initial margin excess release -> COLLATERAL_RETURN
        im_rel = evaluate_initial_margin(
            InitialMarginSpec(
                transfer_id="IM-REL-1",
                instrument_id="INST-PORTFOLIO-1",
                currency="USD",
                poster=TRADER,
                receiver=CCP,
                payment_or_delivery_date=date(2026, 5, 13),
                required_initial_margin=Decimal("300000"),
                posted_initial_margin=Decimal("500000"),
            )
        )
        assert im_rel.cashflow is not None
        assert im_rel.cashflow.cashflow_type is CashFlowType.COLLATERAL_RETURN
        assert im_rel.cashflow.signed_amount == Decimal("200000")

        # Maintenance margin breach: equity $70k < threshold $80k -> restores to IM target $100k => $30k top-up
        mm = evaluate_maintenance_margin(
            MaintenanceMarginSpec(
                transfer_id="MM-CALL-1",
                instrument_id="INST-FUT-ACCT",
                currency="USD",
                account_holder=TRADER,
                clearing_member_or_ccp=CCP,
                payment_or_delivery_date=date(2026, 5, 14),
                current_equity_balance=Decimal("70000"),
                maintenance_threshold=Decimal("80000"),
                initial_margin_target=Decimal("100000"),
            )
        )
        assert mm.breached_threshold is True
        assert mm.funding_required == Decimal("30000")
        assert mm.cashflow is not None and mm.cashflow.cashflow_type is CashFlowType.MAINTENANCE_MARGIN

        # Independent amount (warehouse receipt non-cash -> NO cashflow!) & Additional margin (cash)
        ia = build_independent_amount_transfer(
            transfer_id="IA-WR-1",
            instrument_id="INST-METALS-CSA",
            asset_kind=CollateralAssetKind.WAREHOUSE_RECEIPT,
            currency="USD",
            poster=TRADER,
            receiver=COUNTERPARTY,
            amount_or_supplied_value=Decimal("250000"),
            due_date=date(2026, 5, 14),
            asset_identifier="LME-WR-99812",
            quantity_or_par_value=Decimal("30"),
        )
        assert ia.cashflow is None
        assert ia.non_cash_obligation is not None
        assert ia.non_cash_obligation.asset_kind is CollateralAssetKind.WAREHOUSE_RECEIPT

        add_m = build_additional_margin_transfer(
            transfer_id="ADDM-1",
            instrument_id="INST-CLEARED-1",
            asset_kind=CollateralAssetKind.CASH,
            currency="EUR",
            poster=TRADER,
            receiver=CCP,
            amount_or_supplied_value=Decimal("50000"),
            due_date=date(2026, 5, 14),
        )
        assert add_m.cashflow is not None
        assert add_m.cashflow.economic_purpose is EconomicPurpose.COLLATERAL_MOVEMENT

        # Collateral interest accessible directly from margin/
        ci = build_collateral_interest(
            CollateralInterestSpec(
                cashflow_id="COLL-INT-1",
                instrument_id="INST-CSA-1",
                currency="USD",
                collateral_holder=COUNTERPARTY,
                collateral_poster=TRADER,
                collateral_balance=Decimal("500000"),
                accrual_start=date(2026, 1, 1),
                accrual_end=date(2026, 4, 1),
                payment_date=date(2026, 4, 3),
                fixed_rate=Decimal("0.04"),
            )
        )
        assert ci.cashflow is not None and ci.cashflow.signed_amount == Decimal("5000.00")

    def test_partial_return_substitution_and_multicurrency_mixed_margin_call_fulfilment(self) -> None:
        # Partial cash collateral return ($120k out of $300k posted -> $180k remaining)
        ret = build_collateral_return(
            CollateralReturnSpec(
                return_id="RET-PART-1",
                instrument_id="INST-CSA-1",
                currency="USD",
                collateral_holder=COUNTERPARTY,
                collateral_poster=TRADER,
                payment_or_delivery_date=date(2026, 5, 15),
                posted_balance=Decimal("300000"),
                requested_return_amount=Decimal("120000"),
            )
        )
        assert ret.is_partial_return is True
        assert ret.remaining_posted_balance == Decimal("180000")
        assert ret.cashflow is not None and ret.cashflow.signed_amount == Decimal("120000")

        # Collateral substitution: post $200k T-Bill (non-cash) to release $200k cash
        sub = build_collateral_substitution(
            CollateralSubstitutionSpec(
                substitution_id="SUB-01",
                incoming_transfer=CollateralTransferSpec(
                    transfer_id="SUB-01-IN",
                    instrument_id="INST-CSA-1",
                    margin_type=MarginTypeKind.INITIAL_MARGIN,
                    action=CollateralActionKind.SUBSTITUTE_IN,
                    asset_kind=CollateralAssetKind.GOVERNMENT_SECURITY,
                    asset_identifier="UST-2027",
                    currency="USD",
                    deliverer=TRADER,
                    receiver=COUNTERPARTY,
                    amount_or_supplied_value=Decimal("200000"),
                    payment_or_delivery_date=date(2026, 5, 16),
                ),
                outgoing_release=CollateralTransferSpec(
                    transfer_id="SUB-01-OUT",
                    instrument_id="INST-CSA-1",
                    margin_type=MarginTypeKind.INITIAL_MARGIN,
                    action=CollateralActionKind.SUBSTITUTE_OUT,
                    asset_kind=CollateralAssetKind.CASH,
                    currency="USD",
                    deliverer=COUNTERPARTY,
                    receiver=TRADER,
                    amount_or_supplied_value=Decimal("200000"),
                    payment_or_delivery_date=date(2026, 5, 16),
                ),
            ),
            perspective_party=TRADER,
        )
        assert len(sub.non_cash_obligations) == 1
        assert len(sub.cashflows) == 1
        assert sub.cashflows[0].cashflow_type is CashFlowType.COLLATERAL_RETURN
        assert sub.cashflows[0].signed_amount == Decimal("200000")

        # Margin call for $100,000 USD fulfilled partially in EUR cash ($55k USD value) + non-cash LC ($45k USD value)
        issued = datetime(2026, 5, 18, 9, 0, tzinfo=timezone.utc)
        deadline = datetime(2026, 5, 18, 16, 0, tzinfo=timezone.utc)
        call = issue_margin_call(
            call_id="MC-2026-01",
            instrument_id="INST-CSA-1",
            margin_type=MarginTypeKind.VARIATION_MARGIN,
            caller=COUNTERPARTY,
            responder=TRADER,
            call_currency="USD",
            called_amount=Decimal("100000"),
            issued_at=issued,
            deadline_at=deadline,
            eligible_currencies=("USD", "EUR"),
        )
        assert call.is_overdue(datetime(2026, 5, 18, 17, 0, tzinfo=timezone.utc)) is True

        part1 = call.record_fulfilment(
            fulfilment_id="FUL-1",
            asset_kind=CollateralAssetKind.CASH,
            delivery_currency="EUR",
            delivered_amount=Decimal("50000"),
            supplied_value_in_call_currency=Decimal("55000"),
            fulfilled_at=datetime(2026, 5, 18, 13, 0, tzinfo=timezone.utc),
        )
        assert part1.status is MarginCallStatus.PARTIALLY_FULFILLED
        assert part1.remaining_amount == Decimal("45000")
        assert part1.fulfilments[0].cashflow is not None
        assert part1.fulfilments[0].non_cash_obligation is None

        full = part1.record_fulfilment(
            fulfilment_id="FUL-2",
            asset_kind=CollateralAssetKind.LETTER_OF_CREDIT,
            asset_identifier="LC-BANK-77",
            delivery_currency="USD",
            delivered_amount=Decimal("45000"),
            supplied_value_in_call_currency=Decimal("45000"),
            fulfilled_at=datetime(2026, 5, 18, 15, 30, tzinfo=timezone.utc),
        )
        assert full.status is MarginCallStatus.FULFILLED
        assert full.remaining_amount == Decimal("0")
        assert full.is_overdue(datetime(2026, 5, 18, 17, 0, tzinfo=timezone.utc)) is False
        assert full.fulfilments[1].cashflow is None
        assert full.fulfilments[1].non_cash_obligation is not None
