"""Unit tests for Section 4: CashFlowType categories, extensibility, orthogonal state, derived DueStatus, and EconomicPurpose."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.instruments.cashflows import (
    CalculationStatus,
    CashFlow,
    CashFlowAmount,
    CashFlowCategory,
    CashFlowDirection,
    CashFlowId,
    CashFlowState,
    CashFlowStatus,
    CashFlowType,
    CurrencyCode,
    CustomCashFlowType,
    DueStatus,
    EconomicPurpose,
    InstrumentId,
    InvoiceStatus,
    ObligationStatus,
    PaymentStatus,
    RecordStatus,
    cashflow_category_for,
    default_economic_purpose_for,
    derive_due_status,
)


class TestCashFlowClassificationAndExtensibility:
    def test_every_builtin_cashflow_type_has_category_and_economic_purpose(self) -> None:
        for cf_type in CashFlowType:
            assert isinstance(cf_type.category, CashFlowCategory)
            assert isinstance(cf_type.default_economic_purpose, EconomicPurpose)
            assert cashflow_category_for(cf_type) is cf_type.category
            assert default_economic_purpose_for(cf_type) is cf_type.default_economic_purpose

    def test_all_fourteen_required_categories_covered(self) -> None:
        required_samples = {
            CashFlowCategory.COMMODITY_PURCHASE: (
                CashFlowType.PURCHASE,
                CashFlowType.SALE,
                CashFlowType.DELIVERY_PAYMENT,
                CashFlowType.INVOICE_PAYMENT,
            ),
            CashFlowCategory.DERIVATIVES: (
                CashFlowType.FORWARD_SETTLEMENT,
                CashFlowType.SWAP_SETTLEMENT,
                CashFlowType.FUTURES_SETTLEMENT,
                CashFlowType.OPTION_SETTLEMENT,
            ),
            CashFlowCategory.PREMIUMS: (
                CashFlowType.UPFRONT_PREMIUM,
                CashFlowType.DEFERRED_PREMIUM,
                CashFlowType.PERIODIC_PREMIUM,
            ),
            CashFlowCategory.SETTLEMENT: (
                CashFlowType.FINAL_SETTLEMENT,
                CashFlowType.PERIODIC_SETTLEMENT,
                CashFlowType.PROVISIONAL_SETTLEMENT,
                CashFlowType.ADJUSTMENT,
                CashFlowType.TRUE_UP,
            ),
            CashFlowCategory.FINANCING: (
                CashFlowType.PRINCIPAL,
                CashFlowType.ADVANCE,
                CashFlowType.REPAYMENT,
                CashFlowType.COUPON,
                CashFlowType.INTEREST,
            ),
            CashFlowCategory.MARGIN: (
                CashFlowType.INITIAL_MARGIN,
                CashFlowType.VARIATION_MARGIN,
                CashFlowType.COLLATERAL_RETURN,
                CashFlowType.COLLATERAL_INTEREST,
            ),
            CashFlowCategory.LOGISTICS: (
                CashFlowType.FREIGHT,
                CashFlowType.CHARTER_HIRE,
                CashFlowType.STORAGE_FEE,
                CashFlowType.TRANSPORT_FEE,
                CashFlowType.HANDLING_FEE,
            ),
            CashFlowCategory.CAPACITY: (
                CashFlowType.CAPACITY_RESERVATION,
                CashFlowType.CAPACITY_UTILISATION,
                CashFlowType.CAPACITY_AVAILABILITY,
                CashFlowType.CAPACITY_OVERRUN,
            ),
            CashFlowCategory.PHYSICAL_ADJUSTMENTS: (
                CashFlowType.QUALITY_ADJUSTMENT,
                CashFlowType.QUANTITY_ADJUSTMENT,
                CashFlowType.LOCATION_ADJUSTMENT,
                CashFlowType.MOISTURE_ADJUSTMENT,
                CashFlowType.HEAT_CONTENT_ADJUSTMENT,
            ),
            CashFlowCategory.COMMERCIAL_CHARGES: (
                CashFlowType.COMMISSION,
                CashFlowType.FEE,
                CashFlowType.ROYALTY,
                CashFlowType.INSPECTION_FEE,
                CashFlowType.BROKERAGE,
            ),
            CashFlowCategory.TAXATION: (
                CashFlowType.TAX,
                CashFlowType.DUTY,
                CashFlowType.LEVY,
                CashFlowType.WITHHOLDING,
                CashFlowType.GROSS_UP,
            ),
            CashFlowCategory.COMPENSATION: (
                CashFlowType.PENALTY,
                CashFlowType.DAMAGES,
                CashFlowType.REBATE,
                CashFlowType.REFUND,
                CashFlowType.INSURANCE_PAYOUT,
            ),
            CashFlowCategory.ENVIRONMENTAL: (
                CashFlowType.ALLOWANCE_PAYMENT,
                CashFlowType.CERTIFICATE_PAYMENT,
                CashFlowType.PERFORMANCE_PAYMENT,
                CashFlowType.COMPLIANCE_PAYMENT,
            ),
            CashFlowCategory.TERMINATION: (
                CashFlowType.EARLY_TERMINATION,
                CashFlowType.CANCELLATION_FEE,
                CashFlowType.CLOSEOUT,
                CashFlowType.BREAK_FEE,
            ),
        }
        for category, types in required_samples.items():
            for cf_type in types:
                assert cf_type.category is category

    def test_extensible_custom_cashflow_type_without_modifying_package(self) -> None:
        custom_type = CustomCashFlowType(
            code="lng_boil_off_credit",
            category=CashFlowCategory.LOGISTICS,
            default_economic_purpose=EconomicPurpose.REFUND_OR_CORRECTION,
            description="Contractual LNG vessel boil-off gas adjustment credit",
        )
        cf = CashFlow(
            cashflow_id=CashFlowId("CF-LNG-BOG-1"),
            instrument_id=InstrumentId("INST-LNG-CARGO-1"),
            cashflow_type=custom_type,
            amount=CashFlowAmount.known(Decimal("14200"), "USD"),
            currency=CurrencyCode("USD"),
            direction=CashFlowDirection.RECEIVE,
            payment_date=date(2026, 6, 15),
        )
        assert cf.cashflow_type == custom_type
        assert cf.category is CashFlowCategory.LOGISTICS
        assert cf.economic_purpose is EconomicPurpose.REFUND_OR_CORRECTION
        assert str(custom_type) == "lng_boil_off_credit"


class TestEconomicClassificationSafeguards:
    def test_margin_and_loan_repayments_separated_from_pnl_and_revenue(self) -> None:
        im_cf = CashFlow(
            cashflow_id=CashFlowId("CF-IM-1"),
            instrument_id=InstrumentId("INST-FUT-1"),
            cashflow_type=CashFlowType.INITIAL_MARGIN,
            amount=CashFlowAmount.known(Decimal("250000"), "USD"),
            currency=CurrencyCode("USD"),
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 3, 2),
        )
        assert im_cf.economic_purpose is EconomicPurpose.COLLATERAL_MOVEMENT
        assert im_cf.economic_purpose.is_balance_sheet_transfer is True
        assert im_cf.economic_purpose.is_trading_pnl_component is False
        assert im_cf.economic_purpose.is_commodity_revenue_or_cost is False

        loan_repay_cf = CashFlow(
            cashflow_id=CashFlowId("CF-REPAY-1"),
            instrument_id=InstrumentId("INST-FIN-1"),
            cashflow_type=CashFlowType.REPAYMENT,
            amount=CashFlowAmount.known(Decimal("1000000"), "USD"),
            currency=CurrencyCode("USD"),
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 6, 30),
        )
        assert loan_repay_cf.economic_purpose is EconomicPurpose.FINANCING_PRINCIPAL
        assert loan_repay_cf.economic_purpose.is_balance_sheet_transfer is True
        assert loan_repay_cf.economic_purpose.is_commodity_revenue_or_cost is False

        cargo_cf = CashFlow(
            cashflow_id=CashFlowId("CF-CARGO-1"),
            instrument_id=InstrumentId("INST-PHYS-1"),
            cashflow_type=CashFlowType.PURCHASE,
            amount=CashFlowAmount.known(Decimal("5000000"), "USD"),
            currency=CurrencyCode("USD"),
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 4, 10),
        )
        assert cargo_cf.economic_purpose is EconomicPurpose.PURCHASE_CONSIDERATION
        assert cargo_cf.economic_purpose.is_commodity_revenue_or_cost is True

        # Explicit override is respected
        overridden = CashFlow(
            cashflow_id=CashFlowId("CF-CUSTOM-EP"),
            instrument_id=InstrumentId("INST-FIN-1"),
            cashflow_type=CashFlowType.FIXED,
            economic_purpose=EconomicPurpose.FINANCING_EXPENSE_OR_INCOME,
            amount=CashFlowAmount.known(Decimal("5000"), "USD"),
            currency=CurrencyCode("USD"),
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 4, 10),
        )
        assert overridden.economic_purpose is EconomicPurpose.FINANCING_EXPENSE_OR_INCOME


class TestIndependentStateDimensionsAndDerivedDueStatus:
    def test_simultaneously_determined_invoiced_partially_paid_and_overdue(self) -> None:
        state = CashFlowState(
            calculation_status=CalculationStatus.DETERMINED,
            obligation_status=ObligationStatus.ACTIVE,
            invoice_status=InvoiceStatus.FINAL,
            payment_status=PaymentStatus.PARTIALLY_PAID,
            record_status=RecordStatus.ORIGINAL,
        )
        cf = CashFlow(
            cashflow_id=CashFlowId("CF-INV-OVERDUE-1"),
            instrument_id=InstrumentId("INST-GAS-SUPPLY-1"),
            cashflow_type=CashFlowType.INVOICE_PAYMENT,
            amount=CashFlowAmount.known(Decimal("100000"), "EUR"),
            currency=CurrencyCode("EUR"),
            direction=CashFlowDirection.RECEIVE,
            payment_date=date(2026, 3, 15),
            status=CashFlowStatus.PARTIALLY_SETTLED,
            state=state,
        )

        assert cf.state is not None
        assert cf.state.is_determined is True
        assert cf.state.is_invoiced is True
        assert cf.state.is_partially_settled is True
        assert cf.state.is_active_obligation is True

        # Before deadline -> NOT_YET_DUE
        assert cf.due_status(date(2026, 3, 10), paid_amount=Decimal("40000")) is DueStatus.NOT_YET_DUE
        # On deadline -> DUE
        assert cf.due_status(date(2026, 3, 15), paid_amount=Decimal("40000")) is DueStatus.DUE
        # After deadline with 60,000 EUR still outstanding -> OVERDUE
        assert cf.due_status(date(2026, 3, 20), paid_amount=Decimal("40000")) is DueStatus.OVERDUE
        # Once full 100,000 EUR is paid -> NOT_APPLICABLE (no longer overdue)
        assert cf.due_status(date(2026, 3, 20), paid_amount=Decimal("100000")) is DueStatus.NOT_APPLICABLE

    def test_derived_due_status_with_utc_timestamps_and_cancelled_obligations(self) -> None:
        deadline = datetime(2026, 4, 1, 16, 0, tzinfo=timezone.utc)
        assert (
            derive_due_status(
                evaluation_at=datetime(2026, 4, 1, 15, 59, tzinfo=timezone.utc),
                payment_deadline=deadline,
                outstanding_amount=Decimal("500"),
            )
            is DueStatus.NOT_YET_DUE
        )
        assert (
            derive_due_status(
                evaluation_at=deadline,
                payment_deadline=deadline,
                outstanding_amount=Decimal("500"),
            )
            is DueStatus.DUE
        )
        assert (
            derive_due_status(
                evaluation_at=datetime(2026, 4, 1, 16, 1, tzinfo=timezone.utc),
                payment_deadline=deadline,
                outstanding_amount=Decimal("500"),
            )
            is DueStatus.OVERDUE
        )
        assert (
            derive_due_status(
                evaluation_at=datetime(2026, 4, 2, 12, 0, tzinfo=timezone.utc),
                payment_deadline=deadline,
                outstanding_amount=Decimal("500"),
                obligation_status=ObligationStatus.CANCELLED,
            )
            is DueStatus.NOT_APPLICABLE
        )
        assert (
            derive_due_status(
                evaluation_at=date(2026, 4, 2),
                payment_deadline=None,
                outstanding_amount=Decimal("500"),
            )
            is DueStatus.NOT_APPLICABLE
        )
        # Naive datetime rejected
        with pytest.raises((ValueError, TypeError)):
            derive_due_status(
                evaluation_at=datetime(2026, 4, 1, 12, 0),
                payment_deadline=date(2026, 4, 1),
                outstanding_amount=Decimal("500"),
            )

    def test_state_invariants_and_revision_record_status(self) -> None:
        with pytest.raises(ValueError, match="simultaneously"):
            CashFlowState(
                calculation_status=CalculationStatus.UNRESOLVED,
                payment_status=PaymentStatus.PAID,
            )

        original = CashFlow(
            cashflow_id=CashFlowId("CF-STATE-1"),
            instrument_id=InstrumentId("INST-1"),
            cashflow_type=CashFlowType.PROVISIONAL_SETTLEMENT,
            amount=CashFlowAmount.known(Decimal("1000"), "USD"),
            currency=CurrencyCode("USD"),
            direction=CashFlowDirection.PAY,
            payment_date=date(2026, 5, 1),
        )
        assert original.state is not None
        assert original.state.record_status is RecordStatus.ORIGINAL

        revised = original.with_revision(
            amount=CashFlowAmount.known(Decimal("1050"), "USD"),
            revision_reason="assay_finalised",
        )
        assert revised.state is not None
        assert revised.state.record_status is RecordStatus.AMENDED

        disputed = revised.with_state(revised.state.with_invoice(InvoiceStatus.DISPUTED))
        assert disputed.state is not None
        assert disputed.state.is_disputed is True
        assert revised.state.is_disputed is False
