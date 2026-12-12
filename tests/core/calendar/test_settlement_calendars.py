"""Tests for commodex.core.calendar.settlement_calendars."""

from __future__ import annotations

from datetime import UTC, date, datetime, time

import pytest

import commodex.core.calendar as cal_pkg
from commodex.core.calendar import (
    LatePublicationPolicy,
    SettlementAnchor,
    SettlementAnchorKind,
    SettlementCountingBasis,
    SettlementEventType,
    SettlementPaymentEvent,
    SettlementSchedule,
    YearMonth,
    delivery_schedule,
    generate_monthly_fixing_schedule,
    generate_periodic_swap_settlement_schedule,
    parse_period,
    partition_fixing_schedule_as_of,
    resolve_final_cash_settlement,
    resolve_invoice_due_date,
    resolve_payment_date,
    resolve_reference_settlement_rule,
)
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.composite_calendars import (
    CalendarComponent,
    CalendarDateBasis,
    combine_settlement_calendars,
)
from commodex.core.calendar.enums import (
    BusinessDayConvention,
    CalendarStatus,
    CalendarType,
    EndOfMonthPolicy,
    OverrideType,
)
from commodex.core.calendar.exceptions import (
    HistoricalDataUnavailableError,
    InvalidCalendarError,
    InvalidOffsetError,
    UnconfirmedCalendarError,
    UnknownCalendarError,
)
from commodex.core.calendar.periods.fixings import (
    InMemoryPricingObservationProvider,
    PricingObservation,
)
from commodex.core.calendar.reference import (
    ReferenceLedger,
    ReferenceRecord,
    ReferenceSource,
)
from commodex.core.calendar.registry import CalendarRegistry
from commodex.core.calendar.serialisation import dumps, loads
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarOverride,
    CalendarProvenance,
    HolidayRule,
    UTCTimestamp,
    WeekMask,
)
from commodex.core.calendar.versioning import CalendarVersionHistory

PUB_2026 = UTCTimestamp(datetime(2026, 1, 1, tzinfo=UTC))
REC_2026 = UTCTimestamp(datetime(2026, 1, 2, tzinfo=UTC))


def _prov(
    status: CalendarStatus = CalendarStatus.CONFIRMED,
    published_at: UTCTimestamp | None = PUB_2026,
) -> CalendarProvenance:
    return CalendarProvenance(
        source="TEST.BANK",
        source_id="TEST.BANK",
        status=status,
        published_at=published_at,
    )


def _bank_definition(
    calendar_id: str,
    *,
    holidays: tuple[HolidayRule, ...] = (),
    overrides: tuple[CalendarOverride, ...] = (),
    calendar_type: CalendarType = CalendarType.BANKING,
    status: CalendarStatus = CalendarStatus.CONFIRMED,
    published_at: UTCTimestamp | None = PUB_2026,
    version: str = "1",
) -> CalendarDefinition:
    return CalendarDefinition(
        calendar_id=calendar_id,
        name=calendar_id,
        calendar_type=calendar_type,
        timezone="UTC",
        weekmask=WeekMask.MON_FRI,
        holiday_rules=holidays,
        session_templates=(),
        overrides=overrides,
        valid_from=date(2025, 1, 1),
        valid_to=date(2030, 12, 31),
        version=version,
        provenance=_prov(status=status, published_at=published_at),
    )


class TestAnchorsAndCountingConventions:
    def test_all_five_anchors_and_lags_resolve_explicitly(self):
        chaps = BusinessDayCalendar(holidays=frozenset({date(2027, 5, 3)}))

        # 1. Trade date + 2 settlement business days across weekend + bank holiday (2027-05-03)
        trade_ev = resolve_payment_date(
            date(2027, 4, 30),  # Friday
            anchor_kind=SettlementAnchorKind.TRADE_DATE,
            counting_basis=SettlementCountingBasis.SETTLEMENT_BUSINESS_DAYS,
            offset=2,
            payment_calendar=chaps,
            calendar_id="BANK.GBP.CHAPS",
        )
        # Mon May 3 is CHAPS holiday -> Tue May 4 (+1), Wed May 5 (+2)
        assert trade_ev.due_date == date(2027, 5, 5)
        assert trade_ev.anchor_kind == SettlementAnchorKind.TRADE_DATE

        # 2. Expiry + 2 settlement business days
        exp_ev = resolve_final_cash_settlement(
            date(2027, 3, 25),  # Thursday
            anchor_kind=SettlementAnchorKind.EXPIRY,
            settlement_business_days=2,
            payment_calendar=chaps,
        )
        # Fri Mar 26 (+1), Mon Mar 29 (+2)
        assert exp_ev.due_date == date(2027, 3, 29)
        assert exp_ev.event_type == SettlementEventType.FINAL_CASH_SETTLEMENT

        # 3. End of delivery month (YearMonth / DeliverySchedule) -> 20th of following month, Modified Following
        jan_inv = resolve_invoice_due_date(
            YearMonth(2027, 1),
            day_of_following_month=20,
            holiday_adjustment=BusinessDayConvention.MODIFIED_FOLLOWING,
            payment_calendar=chaps,
        )
        # 2027-02-20 is Saturday -> Modified Following moves to Mon 2027-02-22
        assert jan_inv.anchor_kind == SettlementAnchorKind.END_OF_DELIVERY_MONTH
        assert jan_inv.scheduled_anchor_date == date(2027, 1, 31)
        assert jan_inv.unadjusted_payment_date == date(2027, 2, 20)
        assert jan_inv.due_date == date(2027, 2, 22)
        assert jan_inv.event_type == SettlementEventType.PHYSICAL_INVOICE_DUE

        # 4. DeliverySchedule also resolves end of delivery period cleanly
        feb_sched = delivery_schedule(parse_period("2027-02", convention="UK_GAS"))
        feb_inv = resolve_invoice_due_date(
            feb_sched,
            day_of_following_month=20,
            payment_calendar=chaps,
            unknown_publication="include_unpublished",
        )
        # 2027-03-20 is Saturday -> Mon 2027-03-22
        assert feb_inv.scheduled_anchor_date == date(2027, 2, 28)
        assert feb_inv.due_date == date(2027, 3, 22)

        # 5. Invoice date + Net 30 calendar days, Following
        inv_net30 = resolve_invoice_due_date(
            date(2027, 6, 3),  # +30d = 2027-07-03 (Saturday)
            anchor_kind=SettlementAnchorKind.INVOICE_DATE,
            calendar_days=30,
            holiday_adjustment=BusinessDayConvention.FOLLOWING,
            payment_calendar=chaps,
        )
        assert inv_net30.unadjusted_payment_date == date(2027, 7, 3)
        assert inv_net30.due_date == date(2027, 7, 5)

    def test_holiday_adjustments_following_modified_following_and_preceding(self):
        # 2027-07-31 is Saturday:
        # FOLLOWING -> Mon 2027-08-02 (crosses month boundary)
        # MODIFIED_FOLLOWING -> Fri 2027-07-30 (stays in July)
        # PRECEDING -> Fri 2027-07-30
        bank = BusinessDayCalendar()
        anchor = date(2027, 6, 15)

        ev_f = resolve_payment_date(
            anchor,
            counting_basis=SettlementCountingBasis.DAY_OF_FOLLOWING_MONTH,
            day_of_month=31,
            month_offset=1,
            holiday_adjustment=BusinessDayConvention.FOLLOWING,
            payment_calendar=bank,
            unknown_publication="include_unpublished",
        )
        ev_mf = resolve_payment_date(
            anchor,
            counting_basis=SettlementCountingBasis.DAY_OF_FOLLOWING_MONTH,
            day_of_month=31,
            month_offset=1,
            holiday_adjustment=BusinessDayConvention.MODIFIED_FOLLOWING,
            payment_calendar=bank,
            unknown_publication="include_unpublished",
        )
        ev_p = resolve_payment_date(
            anchor,
            counting_basis=SettlementCountingBasis.DAY_OF_FOLLOWING_MONTH,
            day_of_month=31,
            month_offset=1,
            holiday_adjustment=BusinessDayConvention.PRECEDING,
            payment_calendar=bank,
            unknown_publication="include_unpublished",
        )
        assert ev_f.unadjusted_payment_date == date(2027, 7, 31)
        assert ev_f.due_date == date(2027, 8, 2)
        assert ev_mf.due_date == date(2027, 7, 30)
        assert ev_p.due_date == date(2027, 7, 30)

        # Month-end clamping vs REJECT for 31st in February
        with pytest.raises(InvalidOffsetError):
            resolve_invoice_due_date(
                YearMonth(2027, 1),
                day_of_following_month=31,
                end_of_month_policy=EndOfMonthPolicy.REJECT,
                payment_calendar=bank,
            )

    def test_business_day_of_following_month(self):
        bank = BusinessDayCalendar(holidays=frozenset({date(2027, 2, 1)}))
        ev = resolve_payment_date(
            YearMonth(2027, 1),
            counting_basis=SettlementCountingBasis.BUSINESS_DAY_OF_FOLLOWING_MONTH,
            offset=5,
            month_offset=1,
            payment_calendar=bank,
            unknown_publication="include_unpublished",
        )
        # Feb 1 is holiday -> 5 business days in Feb: Feb 2, 3, 4, 5, 8
        assert ev.due_date == date(2027, 2, 8)


class TestLatePublicationPolicy:
    def test_late_publication_keeps_scheduled_anchor_unless_contract_defers(self):
        # Scheduled final fixing: Friday 2027-01-29; assessment actually published late on Mon 2027-02-01.
        pra_cal = BusinessDayCalendar()
        sched = generate_monthly_fixing_schedule(
            YearMonth(2027, 1),
            benchmark_id="PLATTS.BRENT.DATED",
            calendar=pra_cal,
            local_publication_time=time(16, 30),
        )
        last_fixing = sched.fixings[-1]
        assert last_fixing.scheduled_date == date(2027, 1, 29)

        observations = [
            PricingObservation(
                observation_id=f"OBS:{f.fixing_id}",
                fixing_id=f.fixing_id,
                benchmark_id=f.benchmark_id,
                value="75.0",
                observation_timestamp=f.observation_timestamp,
                published_at=(
                    UTCTimestamp(datetime(2027, 2, 1, 10, 0, tzinfo=UTC))
                    if f.fixing_id == last_fixing.fixing_id
                    else f.observation_timestamp
                ),
                received_at=(
                    UTCTimestamp(datetime(2027, 2, 1, 10, 1, tzinfo=UTC))
                    if f.fixing_id == last_fixing.fixing_id
                    else f.observation_timestamp
                ),
                recorded_at=(
                    UTCTimestamp(datetime(2027, 2, 1, 10, 1, tzinfo=UTC))
                    if f.fixing_id == last_fixing.fixing_id
                    else f.observation_timestamp
                ),
                source_id="PLATTS",
            )
            for f in sched.fixings
        ]
        provider = InMemoryPricingObservationProvider(observations)
        as_of_feb2 = UTCTimestamp(datetime(2027, 2, 2, 12, 0, tzinfo=UTC))
        resolved_fixings = partition_fixing_schedule_as_of(
            sched, as_of=as_of_feb2, provider=provider
        )
        bank = BusinessDayCalendar()

        # Default KEEP_SCHEDULED: late publication does NOT shift payment
        ev_scheduled = resolve_final_cash_settlement(
            resolved_fixings,
            settlement_business_days=2,
            payment_calendar=bank,
            unknown_publication="include_unpublished",
        )
        assert ev_scheduled.scheduled_anchor_date == date(2027, 1, 29)
        assert ev_scheduled.effective_anchor_date == date(2027, 1, 29)
        assert ev_scheduled.publication_date == date(2027, 2, 1)
        assert ev_scheduled.shifted_by_late_publication is False
        assert ev_scheduled.due_date == date(
            2027, 2, 2
        )  # Mon Feb 1 (+1), Tue Feb 2 (+2)
        assert any("did not move payment anchor" in w for w in ev_scheduled.warnings)

        # Explicit contract term DEFER_TO_PUBLICATION shifts anchor to Mon 2027-02-01 -> Wed 2027-02-03
        ev_deferred = resolve_final_cash_settlement(
            resolved_fixings,
            settlement_business_days=2,
            late_publication_policy=LatePublicationPolicy.DEFER_TO_PUBLICATION,
            payment_calendar=bank,
            unknown_publication="include_unpublished",
        )
        assert ev_deferred.scheduled_anchor_date == date(2027, 1, 29)
        assert ev_deferred.effective_anchor_date == date(2027, 2, 1)
        assert ev_deferred.shifted_by_late_publication is True
        assert ev_deferred.due_date == date(2027, 2, 3)

    def test_defer_to_publication_raises_if_final_fixing_not_yet_published(self):
        sched = generate_monthly_fixing_schedule(
            YearMonth(2027, 1),
            benchmark_id="PLATTS.BRENT.DATED",
            calendar=BusinessDayCalendar(),
        )
        provider = InMemoryPricingObservationProvider(())
        as_of_feb2 = UTCTimestamp(datetime(2027, 2, 2, 12, 0, tzinfo=UTC))
        resolved_fixings = partition_fixing_schedule_as_of(
            sched, as_of=as_of_feb2, provider=provider
        )
        with pytest.raises(HistoricalDataUnavailableError):
            resolve_final_cash_settlement(
                resolved_fixings,
                settlement_business_days=2,
                late_publication_policy=LatePublicationPolicy.DEFER_TO_PUBLICATION,
                payment_calendar=BusinessDayCalendar(),
            )


class TestPaymentCalendarsAndHistoricalResolution:
    def test_payment_calendar_differs_from_trading_and_supports_joint_calendars(self):
        trading_cal = _bank_definition(
            "ICE.TRADING", calendar_type=CalendarType.TRADING
        )
        with pytest.raises(InvalidCalendarError):
            resolve_final_cash_settlement(
                date(2027, 5, 28), payment_calendar=trading_cal
            )

        # Joint USD (Memorial Day May 31) + GBP (Spring Bank Holiday May 31) vs US Juneteenth / UK holiday
        usd_fedwire = BusinessDayCalendar(
            holidays=frozenset({date(2027, 5, 31), date(2027, 6, 18)})
        )
        gbp_chaps = BusinessDayCalendar(
            holidays=frozenset({date(2027, 5, 31), date(2027, 6, 7)})
        )
        joint = combine_settlement_calendars(
            "SETTLE.USD+GBP",
            (
                CalendarComponent(
                    "BANK.USD", "1", usd_fedwire, settlement_method="is_business_day"
                ),
                CalendarComponent(
                    "BANK.GBP", "1", gbp_chaps, settlement_method="is_business_day"
                ),
            ),
            date_basis=CalendarDateBasis("UTC"),
        )
        # Anchor Fri 2027-06-04: Mon Jun 7 is GBP closed (+0), Tue Jun 8 (+1), Wed Jun 9 (+2)
        ev = resolve_final_cash_settlement(
            date(2027, 6, 4), settlement_business_days=2, payment_calendar=joint
        )
        assert ev.payment_calendar_id == "SETTLE.USD+GBP"
        assert ev.due_date == date(2027, 6, 9)

        # Sequence shorthand produces identical result
        ev_seq = resolve_final_cash_settlement(
            date(2027, 6, 4),
            settlement_business_days=2,
            payment_calendar=(usd_fedwire, gbp_chaps),
            calendar_id="SETTLE.USD+GBP",
        )
        assert ev_seq.due_date == date(2027, 6, 9)

    def test_historical_registry_and_version_history_enforce_as_of_and_projection(self):
        registry = CalendarRegistry()
        cutoff_early = UTCTimestamp(datetime(2026, 6, 1, tzinfo=UTC))
        ann_sep = UTCTimestamp(datetime(2026, 9, 1, tzinfo=UTC))

        base_def = _bank_definition(
            "BANK.CLEARING.EUR",
            overrides=(
                CalendarOverride(
                    effective_date=date(2027, 5, 4),
                    reason="Special clearing closure",
                    override_type=OverrideType.CLOSURE,
                    published_at=ann_sep,
                ),
            ),
        )
        registry.register_calendar(base_def)

        # Before Sep 2026 notice, May 4 was a normal settlement day: Mon May 3 (+1), Tue May 4 (+2)
        early_ev = resolve_final_cash_settlement(
            date(2027, 4, 30),
            settlement_business_days=2,
            registry=registry,
            calendar_id="BANK.CLEARING.EUR",
            as_of=cutoff_early,
        )
        assert early_ev.due_date == date(2027, 5, 4)

        # After Sep 2026 notice, May 4 closure is visible -> Mon May 3 (+1), Wed May 5 (+2)
        late_ev = resolve_final_cash_settlement(
            date(2027, 4, 30),
            settlement_business_days=2,
            registry=registry,
            calendar_id="BANK.CLEARING.EUR",
            as_of=UTCTimestamp(datetime(2026, 10, 1, tzinfo=UTC)),
        )
        assert late_ev.due_date == date(2027, 5, 5)

        # Projected banking calendar requires explicit allow_projected=True
        proj_def = _bank_definition("BANK.PROJ", status=CalendarStatus.PROJECTED)
        with pytest.raises(UnconfirmedCalendarError):
            resolve_final_cash_settlement(date(2027, 4, 30), payment_calendar=proj_def)
        proj_ev = resolve_final_cash_settlement(
            date(2027, 4, 30), payment_calendar=proj_def, allow_projected=True
        )
        assert proj_ev.is_projected is True

        # Version history with recorded_as_of
        history = (
            CalendarVersionHistory("BANK.HIST")
            .append_version(
                _bank_definition("BANK.HIST", version="v1"),
                recorded_at=REC_2026,
            )
            .append_version(
                _bank_definition(
                    "BANK.HIST",
                    holidays=(HolidayRule("Special Bank Holiday", month=5, day=4),),
                    version="v2",
                    published_at=ann_sep,
                ),
                recorded_at=datetime(2026, 9, 2, tzinfo=UTC),
            )
        )
        hist_early = resolve_final_cash_settlement(
            date(2027, 4, 30),
            settlement_business_days=2,
            payment_calendar=history,
            as_of=cutoff_early,
        )
        hist_late = resolve_final_cash_settlement(
            date(2027, 4, 30),
            settlement_business_days=2,
            payment_calendar=history,
            as_of=datetime(2026, 10, 1, tzinfo=UTC),
        )
        assert hist_early.due_date == date(2027, 5, 4)
        assert hist_late.due_date == date(2027, 5, 5)

        with pytest.raises(UnknownCalendarError):
            resolve_payment_date(date(2027, 1, 4), payment_calendar="UNKNOWN.CAL")

    def test_reference_ledger_settlement_rule_and_periodic_swap_schedule(self):
        source = ReferenceSource("ISDA.BANK", "ISDA", "Commodity Annex")
        rec_t5 = ReferenceRecord(
            record_id="RULE.SWAP.V1",
            entity_id="SETTLE.TTF.SWAP",
            category="settlement_rule",
            version="1",
            version_basis="calendar_date",
            valid_from=date(2026, 1, 1),
            valid_to=None,
            published_at=PUB_2026,
            recorded_at=REC_2026,
            source=source,
            payload={
                "event_type": "periodic_swap_payment",
                "anchor_kind": "end_of_delivery_month",
                "counting_basis": "settlement_business_days",
                "offset": 5,
                "holiday_adjustment": "modified_following",
                "payment_calendar_id": "BANK.TARGET2",
            },
            confirmation_status="confirmed",
            verification_status="official_reference_verified",
        )
        ledger = ReferenceLedger((rec_t5,))
        registry = CalendarRegistry()
        registry.register_calendar(_bank_definition("BANK.TARGET2"))

        ref_calc = resolve_reference_settlement_rule(
            "SETTLE.TTF.SWAP",
            date(2027, 1, 31),
            anchor=YearMonth(2027, 1),
            ledger=ledger,
            registry=registry,
            as_of=UTCTimestamp(datetime(2026, 6, 1, tzinfo=UTC)),
        )
        assert isinstance(ref_calc.value, SettlementPaymentEvent)
        # 5 settlement business days after Sun 2027-01-31 -> Feb 1,2,3,4,5 (Fri Feb 5)
        assert ref_calc.value.due_date == date(2027, 2, 5)

        # Periodic swap schedule across Q1 2027 fixing schedules
        target2 = BusinessDayCalendar()
        fix_q1 = [
            generate_monthly_fixing_schedule(
                YearMonth(2027, m), benchmark_id="ICIS.TTF.DAY_AHEAD"
            )
            for m in (1, 2, 3)
        ]
        swap_sched = generate_periodic_swap_settlement_schedule(
            fix_q1,
            settlement_business_days=2,
            payment_calendar=target2,
            unknown_publication="include_unpublished",
            contract_id="SWAP.TTF.Q127",
        )
        assert isinstance(swap_sched, SettlementSchedule)
        assert len(swap_sched.events) == 3
        assert all(
            ev.event_type == SettlementEventType.PERIODIC_SWAP_PAYMENT
            for ev in swap_sched.events
        )
        assert swap_sched.due_dates == (
            date(2027, 2, 2),
            date(2027, 3, 2),
            date(2027, 4, 2),
        )
        assert len(swap_sched.due_between(date(2027, 2, 1), date(2027, 3, 31))) == 2

        # Serialisation roundtrip
        roundtrip = loads(dumps(swap_sched))
        assert roundtrip.due_dates == swap_sched.due_dates
        assert loads(
            dumps(SettlementAnchor(SettlementAnchorKind.TRADE_DATE, date(2027, 1, 4)))
        ).scheduled_date == date(2027, 1, 4)

    def test_lazy_package_exports(self):
        assert cal_pkg.resolve_payment_date is resolve_payment_date
        assert cal_pkg.resolve_invoice_due_date is resolve_invoice_due_date
        assert (
            cal_pkg.generate_periodic_swap_settlement_schedule
            is generate_periodic_swap_settlement_schedule
        )
