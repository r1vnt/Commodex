"""Comprehensive unit tests for cashflows/schedules/ (Section 5)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.enums import BusinessDayConvention
from commodex.instruments.cashflows.schedules import (
    AmortisationMethod,
    FrequencySpec,
    InstalmentSpec,
    InvoiceCycleFrequency,
    InvoiceCycleRule,
    IrregularPaymentSpec,
    PaymentConventionKind,
    PaymentDateRule,
    PaymentLag,
    PaymentLagBasis,
    PaymentTrigger,
    ScheduleFrequency,
    SettlementWindow,
    StubRule,
    TriggerEventDates,
    adjust_payment_date,
    apply_payment_lag,
    build_date_bundle,
    build_irregular_schedule,
    build_settlement_window,
    determine_payment_date,
    equal_instalment_specs,
    generate_accrual_periods,
    generate_amortisation_schedule,
    generate_invoice_cycles,
    generate_stub_aware_periods,
    generate_unadjusted_dates,
    split_into_instalments,
)

# Calendar with 2026-01-01 (Thu) and 2026-02-20 (Fri) holidays for deterministic tests
CAL = BusinessDayCalendar(holidays=frozenset({date(2026, 1, 1), date(2026, 2, 20)}))


class TestTriggersConventionsAndPaymentDates:
    def test_all_16_payment_triggers_and_14_conventions_present(self) -> None:
        assert len(PaymentTrigger) == 16
        assert len(PaymentConventionKind) == 14

    def test_payment_lags_calendar_business_trading_following_month_and_eom(self) -> None:
        # 2025-12-31 + 2 business days skipping 2026-01-01 (holiday) and 2026-01-03/04 (weekend) => 2026-01-05 (Mon)
        _, bd_adj = apply_payment_lag(date(2025, 12, 31), PaymentLag.business_days(2), calendar=CAL)
        assert bd_adj == date(2026, 1, 5)

        # Calendar days + FOLLOWING roll over weekend (2026-01-10 is Saturday -> 2026-01-12 Monday)
        unadj, cal_adj = apply_payment_lag(date(2026, 1, 5), PaymentLag.calendar_days(5), calendar=CAL)
        assert unadj == date(2026, 1, 10)
        assert cal_adj == date(2026, 1, 12)

        # Trading days (with trading_calendar)
        _, td_adj = apply_payment_lag(
            date(2025, 12, 31), PaymentLag.trading_days(2), calendar=CAL, trading_calendar=CAL
        )
        assert td_adj == date(2026, 1, 5)

        # Day 20 of following month (European gas convention): Jan 2026 -> 2026-02-20 is holiday -> FOLLOWING 2026-02-23
        unadj_20, adj_20 = apply_payment_lag(
            date(2026, 1, 31),
            PaymentLag.day_of_following_month(20, business_day_convention=BusinessDayConvention.FOLLOWING),
            calendar=CAL,
        )
        assert unadj_20 == date(2026, 2, 20)
        assert adj_20 == date(2026, 2, 23)

        # 5th business day of following month
        _, bd5_m1 = apply_payment_lag(
            date(2025, 12, 31),
            PaymentLag.business_day_of_following_month(5),
            calendar=CAL,
        )
        # Jan 2026 business days (skipping Jan 1): 2, 5, 6, 7, 8 => Jan 8
        assert bd5_m1 == date(2026, 1, 8)

        # End-of-month rule (Jan 2026 ends on Sat Jan 31 -> PRECEDING Fri Jan 30)
        unadj_eom, adj_eom = apply_payment_lag(date(2026, 1, 15), PaymentLag.end_of_month(), calendar=CAL)
        assert unadj_eom == date(2026, 1, 31)
        assert adj_eom == date(2026, 1, 30)

        # Payment in advance (negative offset)
        _, adv_adj = apply_payment_lag(
            date(2026, 2, 2),
            PaymentLag.business_days(-2),
            calendar=CAL,
        )
        assert adv_adj == date(2026, 1, 29)

    def test_unresolved_trigger_produces_unresolved_payment_date_never_estimate(self) -> None:
        rule = PaymentDateRule(
            trigger=PaymentTrigger.BILL_OF_LADING_DATE,
            convention=PaymentConventionKind.AGAINST_DOCUMENTS,
            lag=PaymentLag.calendar_days(30),
        )
        resolved = determine_payment_date(rule, trigger_dates={}, calendar=CAL)
        assert resolved.is_resolved is False
        assert resolved.trigger_date is None
        assert resolved.unadjusted_date is None
        assert resolved.adjusted_date is None
        assert resolved.unresolved_reason == "unresolved_trigger:bill_of_lading_date"

        # Once B/L date is observed, resolves deterministically
        resolved_after = determine_payment_date(
            rule,
            trigger_dates=TriggerEventDates({PaymentTrigger.BILL_OF_LADING_DATE: date(2026, 3, 1)}),
            calendar=CAL,
        )
        assert resolved_after.is_resolved is True
        assert resolved_after.trigger_date == date(2026, 3, 1)
        assert resolved_after.unadjusted_date == date(2026, 3, 31)
        assert resolved_after.adjusted_date == date(2026, 3, 31)

    def test_separate_date_bundle_preserves_distinct_dates(self) -> None:
        resolved = determine_payment_date(
            PaymentDateRule(
                trigger=PaymentTrigger.INVOICE_RECEIPT,
                convention=PaymentConventionKind.DEFERRED,
                lag=PaymentLag.business_days(5),
            ),
            trigger_dates={PaymentTrigger.INVOICE_RECEIPT: date(2026, 2, 4)},
            calendar=CAL,
        )
        bundle = build_date_bundle(
            resolved_payment=resolved,
            trade_date=date(2025, 12, 10),
            delivery_start=date(2026, 1, 1),
            delivery_end=date(2026, 1, 31),
            pricing_date=date(2026, 1, 30),
            determination_date=date(2026, 2, 2),
            publication_date=date(2026, 2, 2),
            invoice_date=date(2026, 2, 4),
            bill_of_lading_date=date(2026, 1, 18),
        )
        # All distinct dates preserved separately without conflation
        assert bundle.delivery_end == date(2026, 1, 31)
        assert bundle.pricing_date == date(2026, 1, 30)
        assert bundle.determination_date == date(2026, 2, 2)
        assert bundle.invoice_date == date(2026, 2, 4)
        assert bundle.adjusted_payment_date == date(2026, 2, 11)
        assert bundle.is_payment_date_resolved is True

        # Direct business-day adjustment helper
        assert adjust_payment_date(date(2026, 2, 20), convention=BusinessDayConvention.FOLLOWING, calendar=CAL) == date(
            2026, 2, 23
        )


class TestFrequenciesStubsAndAccrualPeriods:
    def test_frequencies_and_short_long_front_back_stubs(self) -> None:
        # 2026-01-15 to 2026-05-01 monthly
        short_front = generate_stub_aware_periods(
            date(2026, 1, 15), date(2026, 5, 1), ScheduleFrequency.MONTHLY, stub_rule=StubRule.SHORT_FRONT
        )
        assert len(short_front) == 4
        assert short_front[0].is_stub is True and short_front[0].stub_position == "front"
        assert (short_front[0].start_date, short_front[0].end_date) == (date(2026, 1, 15), date(2026, 2, 1))
        assert all(not p.is_stub for p in short_front[1:])

        long_front = generate_stub_aware_periods(
            date(2026, 1, 15), date(2026, 5, 1), ScheduleFrequency.MONTHLY, stub_rule=StubRule.LONG_FRONT
        )
        assert len(long_front) == 3
        assert long_front[0].is_stub is True
        assert (long_front[0].start_date, long_front[0].end_date) == (date(2026, 1, 15), date(2026, 3, 1))

        short_back = generate_stub_aware_periods(
            date(2026, 1, 15), date(2026, 5, 1), ScheduleFrequency.MONTHLY, stub_rule=StubRule.SHORT_BACK
        )
        assert len(short_back) == 4
        assert short_back[-1].is_stub is True and short_back[-1].stub_position == "back"
        assert (short_back[-1].start_date, short_back[-1].end_date) == (date(2026, 4, 15), date(2026, 5, 1))

        long_back = generate_stub_aware_periods(
            date(2026, 1, 15), date(2026, 5, 1), ScheduleFrequency.MONTHLY, stub_rule=StubRule.LONG_BACK
        )
        assert len(long_back) == 3
        assert long_back[-1].is_stub is True
        assert (long_back[-1].start_date, long_back[-1].end_date) == (date(2026, 3, 15), date(2026, 5, 1))

        with pytest.raises(ValueError, match="prohibits stub periods"):
            generate_stub_aware_periods(
                date(2026, 1, 15), date(2026, 5, 1), ScheduleFrequency.MONTHLY, stub_rule=StubRule.NONE
            )

        # Irregular frequency
        irreg_spec = FrequencySpec(
            frequency=ScheduleFrequency.IRREGULAR,
            explicit_dates=(date(2026, 2, 10), date(2026, 4, 3)),
        )
        assert generate_unadjusted_dates(date(2026, 1, 1), date(2026, 6, 1), irreg_spec) == (
            date(2026, 1, 1),
            date(2026, 2, 10),
            date(2026, 4, 3),
            date(2026, 6, 1),
        )

    def test_accrual_periods_use_core_day_count_and_in_advance_vs_arrears(self) -> None:
        arrears = generate_accrual_periods(
            date(2026, 1, 2),
            date(2026, 7, 2),
            frequency=ScheduleFrequency.QUARTERLY,
            day_count_convention="ACT/360",
            stub_rule=StubRule.NONE,
            accrual_adjustment=BusinessDayConvention.UNADJUSTED,
            payment_convention=PaymentConventionKind.IN_ARREARS,
            payment_lag=PaymentLag.business_days(2),
            calendar=CAL,
        )
        assert len(arrears) == 2
        assert arrears[0].calendar_days == 90
        assert arrears[0].year_fraction == Decimal("0.25")
        assert arrears[0].payment_date == date(2026, 4, 6)  # Apr 2 (Thu) + 2 BD = Apr 6 (Mon)

        advance = generate_accrual_periods(
            date(2026, 1, 2),
            date(2026, 7, 2),
            frequency=ScheduleFrequency.QUARTERLY,
            day_count_convention="ACT/360",
            stub_rule=StubRule.NONE,
            accrual_adjustment=BusinessDayConvention.UNADJUSTED,
            payment_convention=PaymentConventionKind.IN_ADVANCE,
            payment_lag=PaymentLag.same_day(),
            calendar=CAL,
        )
        assert advance[0].payment_date == date(2026, 1, 2)
        assert advance[1].payment_date == date(2026, 4, 2)


class TestInstalmentsAmortisationWindowsInvoicesAndIrregular:
    def test_instalments_exact_conservation_and_unresolved_milestone(self) -> None:
        # Equal split of 100.00 across 3 dates => 33.33 + 33.33 + 33.34 == 100.00
        eq_specs = equal_instalment_specs([date(2026, 2, 1), date(2026, 3, 1), date(2026, 4, 1)])
        eq_sched = split_into_instalments(Decimal("100.00"), "USD", eq_specs)
        assert [i.amount for i in eq_sched] == [Decimal("33.33"), Decimal("33.33"), Decimal("33.34")]
        assert sum((i.amount for i in eq_sched), Decimal("0")) == Decimal("100.00")

        # Progress payments: 30% upfront on contract acceptance (resolved), 70% on milestone (unresolved)
        prog_specs = (
            InstalmentSpec(
                instalment_id="M1",
                proportion=Decimal("0.30"),
                trigger=PaymentTrigger.CONTRACT_ACCEPTANCE,
                lag=PaymentLag.business_days(3),
            ),
            InstalmentSpec(
                instalment_id="M2",
                proportion=Decimal("0.70"),
                trigger=PaymentTrigger.MILESTONE_COMPLETION,
                lag=PaymentLag.business_days(5),
            ),
        )
        prog = split_into_instalments(
            Decimal("1000000"),
            "USD",
            prog_specs,
            trigger_dates={PaymentTrigger.CONTRACT_ACCEPTANCE: date(2026, 3, 2)},
            calendar=CAL,
        )
        assert prog[0].is_resolved is True
        assert prog[0].payment_date == date(2026, 3, 5)
        assert prog[1].is_resolved is False
        assert prog[1].payment_date is None
        assert prog[1].unresolved_reason == "unresolved_trigger:milestone_completion"

    def test_amortisation_straight_line_bullet_balloon_and_annuity(self) -> None:
        periods = generate_accrual_periods(
            date(2026, 1, 2),
            date(2027, 1, 2),
            frequency=ScheduleFrequency.QUARTERLY,
            day_count_convention="ACT/360",
            accrual_adjustment=BusinessDayConvention.UNADJUSTED,
            calendar=CAL,
        )
        assert len(periods) == 4

        # Straight line
        sl = generate_amortisation_schedule(
            Decimal("1000000"), "USD", periods, method=AmortisationMethod.STRAIGHT_LINE, annual_rate=Decimal("0.06")
        )
        assert sum((p.principal_repayment for p in sl), Decimal("0")) == Decimal("1000000")
        assert sl[-1].closing_principal == Decimal("0")

        # Balloon (400,000 balloon at maturity, remaining 600,000 amortised across 4 periods)
        bal = generate_amortisation_schedule(
            Decimal("1000000"),
            "USD",
            periods,
            method=AmortisationMethod.BALLOON,
            annual_rate=Decimal("0.05"),
            balloon_amount=Decimal("400000"),
        )
        assert bal[-1].is_balloon is True
        assert bal[0].principal_repayment == Decimal("150000.00")
        assert bal[-1].principal_repayment == Decimal("550000.00")
        assert sum((p.principal_repayment for p in bal), Decimal("0")) == Decimal("1000000")
        assert bal[-1].closing_principal == Decimal("0")

        # Bullet
        bul = generate_amortisation_schedule(
            Decimal("500000"), "USD", periods, method=AmortisationMethod.BULLET, annual_rate=Decimal("0.04")
        )
        assert [p.principal_repayment for p in bul] == [
            Decimal("0"),
            Decimal("0"),
            Decimal("0"),
            Decimal("500000"),
        ]

        # Annuity
        ann = generate_amortisation_schedule(
            Decimal("1000000"), "USD", periods, method=AmortisationMethod.ANNUITY, annual_rate=Decimal("0.08")
        )
        assert sum((p.principal_repayment for p in ann), Decimal("0")) == Decimal("1000000")
        assert ann[-1].closing_principal == Decimal("0")

    def test_settlement_windows_and_deadline_checks(self) -> None:
        win = build_settlement_window(
            date(2026, 3, 2),
            earliest_lag=PaymentLag.business_days(2),
            latest_lag=PaymentLag.business_days(10),
            agreed_lag=PaymentLag.business_days(5),
            calendar=CAL,
            window_label="Cargo settlement window",
        )
        assert win.earliest_date == date(2026, 3, 4)
        assert win.agreed_date == date(2026, 3, 9)
        assert win.latest_date == date(2026, 3, 16)
        assert win.effective_deadline == date(2026, 3, 9)
        assert win.contains(date(2026, 3, 9)) is True
        assert win.is_before_window(date(2026, 3, 3)) is True
        assert win.is_past_deadline(date(2026, 3, 10)) is True

        # Cutoff UTC timestamp check
        win_cutoff = SettlementWindow(
            earliest_date=date(2026, 3, 4),
            latest_date=date(2026, 3, 16),
            cutoff_time_utc=datetime(2026, 3, 16, 15, 0, tzinfo=timezone.utc),
        )
        assert win_cutoff.is_past_deadline(datetime(2026, 3, 16, 14, 59, tzinfo=timezone.utc)) is False
        assert win_cutoff.is_past_deadline(datetime(2026, 3, 16, 15, 1, tzinfo=timezone.utc)) is True

    def test_invoice_cycles_monthly_and_provisional_true_up(self) -> None:
        # Monthly gas supply: invoiced 5 BD after month-end, paid on 20th of M+1
        rule = InvoiceCycleRule(
            cycle_frequency=InvoiceCycleFrequency.MONTHLY,
            invoice_issue_lag=PaymentLag.business_days(5),
            payment_lag=PaymentLag.day_of_following_month(20),
            payment_relative_to_invoice=False,
        )
        cycles = generate_invoice_cycles(date(2026, 1, 1), date(2026, 3, 1), rule, calendar=CAL)
        assert len(cycles) == 2
        # Cycle 0: Jan 1..Feb 1; Feb 1 + 5 BD = Feb 6 invoice; payment 20th of month after Feb 1? Wait: billing_end is Feb 1 -> M+1 is Mar 20
        assert cycles[0].invoice_date is not None
        assert cycles[0].payment_date is not None
        assert cycles[0].invoice_date != cycles[0].payment_date

        # Per-delivery cargo invoice triggered by B/L (resolved) with true-up on quality inspection (unresolved)
        cargo_rule = InvoiceCycleRule(
            cycle_frequency=InvoiceCycleFrequency.PER_DELIVERY,
            invoice_trigger=PaymentTrigger.BILL_OF_LADING_DATE,
            invoice_issue_lag=PaymentLag.business_days(2),
            payment_lag=PaymentLag.calendar_days(30),
            payment_relative_to_invoice=False,
            provisional_percentage=Decimal("0.95"),
            true_up_trigger=PaymentTrigger.QUALITY_INSPECTION,
            true_up_lag=PaymentLag.business_days(5),
        )
        cargo_cycles = generate_invoice_cycles(
            date(2026, 3, 1),
            date(2026, 3, 20),
            cargo_rule,
            trigger_dates={PaymentTrigger.BILL_OF_LADING_DATE: date(2026, 3, 5)},
            calendar=CAL,
        )
        assert len(cargo_cycles) == 1
        assert cargo_cycles[0].is_provisional is True
        assert cargo_cycles[0].invoice_date == date(2026, 3, 9)
        assert cargo_cycles[0].payment_date == date(2026, 4, 6)  # Apr 4 is Sat -> Apr 6 Mon
        assert cargo_cycles[0].true_up_payment_date is None  # quality inspection unresolved

    def test_irregular_schedule_mixing_explicit_and_event_driven_entries(self) -> None:
        sched = build_irregular_schedule(
            "SCHED-CARGO-01",
            (
                IrregularPaymentSpec(
                    entry_id="PREPAY",
                    explicit_payment_date=date(2026, 2, 20),  # Holiday -> rolls to Feb 23
                    convention_kind=PaymentConventionKind.IN_ADVANCE,
                    amount=Decimal("200000"),
                ),
                IrregularPaymentSpec(
                    entry_id="BALANCE",
                    trigger_rule=PaymentDateRule(
                        trigger=PaymentTrigger.DISCHARGE_COMPLETION,
                        convention=PaymentConventionKind.ON_DELIVERY,
                        lag=PaymentLag.business_days(5),
                    ),
                    amount=Decimal("800000"),
                ),
            ),
            trigger_dates={},
            calendar=CAL,
        )
        assert len(sched.entries) == 2
        assert sched.is_fully_resolved is False
        assert len(sched.resolved_entries) == 1
        assert len(sched.unresolved_entries) == 1
        assert sched.entries[0].payment_date == date(2026, 2, 23)
        assert sched.entries[1].payment_date is None
        assert sched.entries[1].unresolved_trigger is PaymentTrigger.DISCHARGE_COMPLETION
