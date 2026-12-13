from datetime import date
from decimal import Decimal

import pytest

from commodex.core.calendar.enums import CalendarType
from commodex.core.calendar.settlement_calendars import SettlementCountingBasis
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarProvenance,
    HolidayRule,
    WeekMask,
)
from commodex.core.conventions import payment
from commodex.core.conventions.payment import (
    CashAgainstDocumentsRule,
    DeferredPaymentRule,
    DocumentaryCollectionConvention,
    DocumentaryCollectionType,
    InstalmentMilestone,
    InstalmentScheduleConvention,
    InvoiceIssuanceTrigger,
    InvoicingConvention,
    LatePaymentInterestBasis,
    LatePaymentRule,
    LetterOfCreditConvention,
    LetterOfCreditType,
    PaymentAnchorType,
    PaymentBasisRule,
    PaymentBasisType,
    PaymentConvention,
    PaymentLagUnit,
    PaymentTermType,
    PaymentValidationError,
    PrepaymentRule,
    allocate_instalment_amounts,
    business_days_lag,
    calendar_days_lag,
    default_payment_terms,
    late_payment_charge,
    validate_payment_convention,
)


def _test_banking_calendar() -> CalendarDefinition:
    # Mon-Fri calendar with Monday 2026-06-08 as a bank holiday
    return CalendarDefinition(
        calendar_id="TEST-BANK",
        name="Test Banking Calendar",
        calendar_type=CalendarType.BANKING,
        timezone="UTC",
        weekmask=WeekMask.MON_FRI,
        holiday_rules=(
            HolidayRule(name="Test Bank Holiday", month=6, day=8),
        ),
        session_templates=(),
        overrides=(),
        valid_from=date(2020, 1, 1),
        valid_to=None,
        version="1",
        provenance=CalendarProvenance(source="unit-test"),
    )


def test_all_thirteen_payment_terms_exist():
    expected = (
        "ADVANCE_PAYMENT",
        "CASH_ON_DELIVERY",
        "CASH_AGAINST_DOCUMENTS",
        "NET_N",
        "END_OF_MONTH",
        "INVOICE_DATE",
        "BILL_OF_LADING",
        "PROVISIONAL_PAYMENT",
        "INSTALMENT_PAYMENT",
        "DEFERRED_PAYMENT",
        "OPEN_ACCOUNT",
        "LETTER_OF_CREDIT",
        "DOCUMENTARY_COLLECTION",
    )
    assert tuple(t.name for t in PaymentTermType) == expected
    for term in PaymentTermType:
        rule = default_payment_terms(term)
        assert rule.term_type is term


def test_calendar_day_vs_business_day_lags_resolve_differently_via_settlement_calendars():
    cal = _test_banking_calendar()
    # Anchor = Friday 2026-06-05. Sat 6 & Sun 7 are weekend; Mon 8 is bank holiday.
    # +3 calendar days -> Mon 2026-06-08 -> FOLLOWING rolls to Tue 2026-06-09.
    # +3 business days -> Tue 9 (1), Wed 10 (2), Thu 11 (3) -> Thu 2026-06-11!
    cal_conv = PaymentConvention(
        convention_id="NET-3-CAL",
        version="1",
        payment_terms=default_payment_terms(
            PaymentTermType.NET_N, lag_days=3, lag_unit=PaymentLagUnit.CALENDAR_DAYS, calendar_id="TEST-BANK"
        ),
    )
    bus_conv = PaymentConvention(
        convention_id="NET-3-BUS",
        version="1",
        payment_terms=default_payment_terms(
            PaymentTermType.NET_N, lag_days=3, lag_unit=PaymentLagUnit.BUSINESS_DAYS, calendar_id="TEST-BANK"
        ),
    )
    assert cal_conv.lag_rule.is_calendar_day_lag is True
    assert cal_conv.lag_rule.is_business_day_lag is False
    assert bus_conv.lag_rule.is_business_day_lag is True
    assert cal_conv.to_calendar_lag_rule().counting_basis is SettlementCountingBasis.CALENDAR_DAYS
    assert bus_conv.to_calendar_lag_rule().counting_basis is SettlementCountingBasis.SETTLEMENT_BUSINESS_DAYS

    ev_cal = cal_conv.resolve_payment_event(date(2026, 6, 5), cal)
    ev_bus = bus_conv.resolve_payment_event(date(2026, 6, 5), cal)
    assert ev_cal.due_date == date(2026, 6, 9)
    assert ev_bus.due_date == date(2026, 6, 11)
    assert ev_cal.due_date != ev_bus.due_date

    # End-of-month payment: 20th of following month (May 2026 -> Sat 2026-06-20 -> Mon 2026-06-22)
    eom_conv = PaymentConvention(
        convention_id="EOM-20TH",
        version="1",
        payment_terms=default_payment_terms(
            PaymentTermType.END_OF_MONTH, day_of_following_month=20, calendar_id="TEST-BANK"
        ),
    )
    ev_eom = eom_conv.resolve_payment_event(date(2026, 5, 31), cal)
    assert ev_eom.due_date == date(2026, 6, 22)


def test_instalments_prepayment_deferred_late_payment_and_documentary_terms():
    # Instalment schedule with exact rounding reconciliation on final milestone
    schedule = InstalmentScheduleConvention(
        milestones=(
            InstalmentMilestone("deposit", Decimal("0.30"), PaymentAnchorType.TRADE_DATE, business_days_lag(2)),
            InstalmentMilestone("shipment", Decimal("0.50"), PaymentAnchorType.BILL_OF_LADING_DATE, calendar_days_lag(5)),
            InstalmentMilestone("final", Decimal("0.20"), PaymentAnchorType.INVOICE_DATE, calendar_days_lag(30)),
        )
    )
    allocs = allocate_instalment_amounts(Decimal("100.01"), schedule, decimal_places=2)
    assert sum((amt for _, amt in allocs), Decimal(0)) == Decimal("100.01")

    # Late payment simple interest using Day Count year_fraction
    late_rule = LatePaymentRule(
        interest_basis=LatePaymentInterestBasis.SIMPLE,
        grace_period_days=3,
        benchmark_rate_id="SOFR",
        spread_bps=Decimal("200"),
        day_count_basis="ACT/360",
    )
    # 100,000 * (0.05 + 0.02) * (30/360) = 583.33
    charge = late_payment_charge(
        late_rule,
        overdue_amount=Decimal("100000"),
        year_fraction=Decimal("30") / Decimal("360"),
        benchmark_annual_rate=Decimal("0.05"),
    )
    assert charge == Decimal("583.33")

    # Documentary conventions & validation
    lc_conv = PaymentConvention(
        convention_id="LC-USANCE-60",
        version="1",
        payment_terms=default_payment_terms(PaymentTermType.LETTER_OF_CREDIT, lag_days=60),
        payment_basis=PaymentBasisRule(PaymentBasisType.FULL_INVOICE, currency="USD"),
        invoicing=InvoicingConvention(InvoiceIssuanceTrigger.ON_BILL_OF_LADING, allow_provisional_invoice=True),
        letter_of_credit=LetterOfCreditConvention(
            lc_type=LetterOfCreditType.USANCE,
            irrevocable=True,
            confirmed=True,
            usance_days=60,
            required_documents=("bill_of_lading", "commercial_invoice", "certificate_of_origin"),
        ),
        late_payment=late_rule,
    )
    validate_payment_convention(lc_conv)

    # Documentary collection (D/A requires tenor > 0)
    dc = DocumentaryCollectionConvention(
        collection_type=DocumentaryCollectionType.DOCUMENTS_AGAINST_ACCEPTANCE,
        tenor_days=30,
        required_documents=("bill_of_lading", "draft"),
    )
    assert dc.tenor_days == 30

    cad = CashAgainstDocumentsRule(required_documents=("bill_of_lading", "commercial_invoice"))
    assert len(cad.required_documents) == 2

    # Advance payment & Deferred payment
    adv_conv = PaymentConvention(
        convention_id="ADV-1",
        version="1",
        payment_terms=default_payment_terms(PaymentTermType.ADVANCE_PAYMENT, lag_days=-3),
        prepayment=PrepaymentRule(prepayment_fraction=Decimal("1"), lag_rule=business_days_lag(-3)),
    )
    validate_payment_convention(adv_conv)

    def_conv = PaymentConvention(
        convention_id="DEF-1",
        version="1",
        payment_terms=default_payment_terms(PaymentTermType.DEFERRED_PAYMENT, lag_days=90),
        deferred_payment=DeferredPaymentRule(
            deferral_lag=calendar_days_lag(90),
            interest_bearing=True,
            annual_rate=Decimal("0.06"),
            day_count_basis="ACT/360",
        ),
    )
    validate_payment_convention(def_conv)

    # Validation catches missing required sub-rules & missing business-day calendar
    bad_lc = PaymentConvention(
        convention_id="BAD-LC",
        version="1",
        payment_terms=default_payment_terms(PaymentTermType.LETTER_OF_CREDIT),
    )
    with pytest.raises(PaymentValidationError, match="letter_of_credit"):
        validate_payment_convention(bad_lc)

    no_cal_bus = PaymentConvention(
        convention_id="NO-CAL",
        version="1",
        payment_terms=default_payment_terms(PaymentTermType.INVOICE_DATE, lag_days=2),
    )
    with pytest.raises(PaymentValidationError, match="payment_calendar_id"):
        validate_payment_convention(no_cal_bus, require_calendar_for_business_days=True)


def test_payment_package_all_exports_resolvable():
    for name in payment.__all__:
        assert hasattr(payment, name)
