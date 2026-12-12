"""Settlement interface regressions from the Calendar v1 review."""

from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta

import pytest

from commodex.core.calendar import (
    SettlementAnchor,
    SettlementLagRule,
    SettlementRuleSpec,
    YearMonth,
    delivery_schedule,
    generate_monthly_fixing_schedule,
    generate_periodic_swap_settlement_schedule,
    generate_settlement_schedule,
    partition_fixing_schedule_as_of,
    resolve_invoice_due_date,
    resolve_payment_date,
    resolve_reference_settlement_rule,
    resolve_settlement_anchor,
)
from commodex.core.calendar.business_days import BusinessDayCalendar
from commodex.core.calendar.exceptions import (
    HistoricalDataUnavailableError,
    InvalidCalendarError,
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
from commodex.core.calendar.serialisation import dumps, loads
from commodex.core.calendar.types import HolidayRule, UTCTimestamp
from commodex.core.calendar.versioning import CalendarVersionHistory
from tests.core.calendar.test_settlement_calendars import (
    PUB_2026,
    REC_2026,
    _bank_definition,
)


def ts(day):
    return UTCTimestamp(datetime.fromisoformat(day).replace(tzinfo=UTC))


def settlement_ledger():
    return ReferenceLedger(
        (
            ReferenceRecord(
                record_id="SETTLE.TEST.V1",
                entity_id="SETTLE.TEST",
                category="settlement_rule",
                version="1",
                version_basis="calendar_date",
                valid_from=date(2026, 1, 1),
                valid_to=None,
                published_at=PUB_2026,
                recorded_at=REC_2026,
                source=ReferenceSource("TEST.ANNEX", "Test", "Terms"),
                payload={
                    "anchor_kind": "end_of_delivery_month",
                    "offset": 1,
                    "payment_calendar_id": "BANK.TEST",
                },
                confirmation_status="confirmed",
                verification_status="official_reference_verified",
            ),
        )
    )


def test_settlement_both_cutoffs_match_direct_and_reference_and_roundtrip():
    public = ts("2027-01-30T12:00:00")
    recorded = ts("2027-01-15T12:00:00")
    history = (
        CalendarVersionHistory("BANK.TEST")
        .append_version(
            _bank_definition("BANK.TEST", version="1"), recorded_at=REC_2026
        )
        .append_version(
            _bank_definition(
                "BANK.TEST",
                version="2",
                published_at=ts("2027-01-10"),
                holidays=(HolidayRule("Late ingestion", month=2, day=1),),
            ),
            recorded_at=ts("2027-01-20"),
        )
    )
    direct = resolve_payment_date(
        YearMonth(2027, 1),
        offset=1,
        payment_calendar=history,
        calendar_id="BANK.TEST",
        as_of=public,
        recorded_as_of=recorded,
    )
    backed = resolve_reference_settlement_rule(
        "SETTLE.TEST",
        date(2027, 1, 31),
        anchor=YearMonth(2027, 1),
        ledger=settlement_ledger(),
        payment_calendar=history,
        as_of=public,
        recorded_as_of=recorded,
    )
    assert direct.due_date == backed.value.due_date == date(2027, 2, 1)
    restored = loads(dumps(backed))
    assert restored == backed
    assert restored.value.as_of == public
    assert restored.value.recorded_as_of == recorded
    assert restored.resolution.records[0].record_id == "SETTLE.TEST.V1"
    assert resolve_payment_date(
        YearMonth(2027, 1),
        offset=1,
        payment_calendar=history,
        calendar_id="BANK.TEST",
        as_of=public,
    ).due_date == date(2027, 2, 2)


def fixing_summary():
    schedule = generate_monthly_fixing_schedule(
        YearMonth(2027, 1),
        benchmark_id="TEST.PRICE",
        calendar=BusinessDayCalendar(),
        local_publication_time=time(16),
    )
    final = schedule.fixings[-1]
    publication = ts("2027-02-01T00:30:00")
    obs = PricingObservation(
        observation_id="TEST.OBS",
        fixing_id=final.fixing_id,
        benchmark_id=final.benchmark_id,
        value="11",
        observation_timestamp=final.observation_timestamp,
        published_at=publication,
        received_at=publication,
        recorded_at=publication,
        source_id="TEST",
    )
    return partition_fixing_schedule_as_of(
        schedule,
        as_of=ts("2027-02-02"),
        provider=InMemoryPricingObservationProvider((obs,)),
    )


def test_fixing_summary_cutoff_and_local_publication_timestamp():
    summary = fixing_summary()
    with pytest.raises(HistoricalDataUnavailableError, match="cutoff"):
        resolve_payment_date(summary, as_of=ts("2027-01-30"))
    # Even a forged earlier summary cutoff cannot conceal a future observation.
    with pytest.raises(HistoricalDataUnavailableError, match="publication"):
        resolve_payment_date(
            replace(summary, as_of=ts("2027-01-30")), as_of=ts("2027-01-30")
        )
    event = resolve_payment_date(
        summary,
        timezone_name="America/New_York",
        lag_rule=SettlementLagRule(late_publication_policy="defer_to_publication"),
        payment_calendar=_bank_definition("BANK.TEST"),
    )
    assert event.publication_date == date(2027, 1, 31)
    assert event.publication_timestamp == ts("2027-02-01T00:30:00")
    assert event.as_of == summary.as_of
    assert loads(dumps(event)) == event


def test_final_fixing_uses_scheduled_order_despite_rolls_and_publications():
    summary = fixing_summary()
    first, final = summary.entries[0], summary.entries[-1]
    # The earlier scheduled fixing rolls beyond the final scheduled fixing.
    first = replace(first, fixing=replace(first.fixing, adjusted_date=date(2027, 2, 5)))
    unordered = replace(summary, entries=(final, first))
    anchor = resolve_settlement_anchor(unordered)
    assert anchor.scheduled_date == date(2027, 1, 29)
    assert anchor.publication_timestamp == ts("2027-02-01T00:30:00")
    schedule = generate_monthly_fixing_schedule(
        YearMonth(2027, 1), benchmark_id="TEST.PRICE", calendar=BusinessDayCalendar()
    )
    assert resolve_settlement_anchor(
        replace(schedule, fixings=tuple(reversed(schedule.fixings)))
    ).scheduled_date == date(2027, 1, 29)


def test_delivery_anchor_choices_agree_across_period_and_schedule_families():
    from commodex.core.calendar.periods.types import PricingPeriodContext
    from commodex.core.calendar.physical.power_delivery import (
        example_peakload_convention,
        resolve_power_delivery,
    )

    public = ts("2026-12-01")
    convention = example_peakload_convention(
        timezone="Europe/London",
        published_at=PUB_2026,
        recorded_at=REC_2026,
        effective_from=date(2026, 1, 1),
    )
    physical = resolve_power_delivery(
        "JAN27",
        convention,
        context=PricingPeriodContext(
            as_of=public, reference_timestamp=public, strict=False
        ),
    )
    period = physical.period
    legacy = delivery_schedule(period)
    for item in (period, physical, legacy):
        assert resolve_settlement_anchor(
            item, kind="end_of_delivery_month"
        ).scheduled_date == date(2027, 1, 31)
        assert resolve_settlement_anchor(
            item, kind="end_of_delivery_period"
        ).scheduled_date == date(2027, 1, 31)
        assert resolve_settlement_anchor(
            item, kind="last_eligible_delivery_day"
        ).scheduled_date == date(2027, 1, 29)
    from commodex.core.calendar.periods.arithmetic import clip_period

    shortened = clip_period(period, period.start, period.start + timedelta(days=14))
    assert resolve_settlement_anchor(
        shortened, kind="end_of_delivery_period"
    ).scheduled_date == date(2027, 1, 14)
    assert resolve_settlement_anchor(
        shortened, kind="end_of_delivery_month"
    ).scheduled_date == date(2027, 1, 31)


def test_reference_rejects_override_anchor_kind_and_calendar_identity():
    options = {"ledger": settlement_ledger(), "as_of": ts("2027-01-30")}
    with pytest.raises(ValueError, match="kind conflict"):
        resolve_reference_settlement_rule(
            "SETTLE.TEST",
            date(2027, 1, 31),
            anchor=SettlementAnchor("invoice_date", date(2027, 1, 31)),
            payment_calendar=_bank_definition("BANK.TEST"),
            **options,
        )
    with pytest.raises(InvalidCalendarError, match="identity"):
        resolve_reference_settlement_rule(
            "SETTLE.TEST",
            date(2027, 1, 31),
            payment_calendar=_bank_definition("BANK.OTHER"),
            **options,
        )


def test_schedule_contract_and_payment_leg_ids_are_unique_and_stable():
    args = {
        "anchors": (YearMonth(2027, 1), YearMonth(2027, 2)),
        "lag_rule": SettlementLagRule(offset=2),
    }
    a = generate_settlement_schedule(contract_id="A", **args)
    b = generate_settlement_schedule(contract_id="B", **args)
    assert a.schedule_id != b.schedule_id
    assert not {e.event_id for e in a.events} & {e.event_id for e in b.events}
    assert generate_settlement_schedule(contract_id="A", **args) == a
    reordered = generate_settlement_schedule(
        contract_id="A", **{**args, "anchors": tuple(reversed(args["anchors"]))}
    )
    assert {e.event_id for e in a.events} == {e.event_id for e in reordered.events}
    with pytest.raises(ValueError, match="contract_id"):
        generate_settlement_schedule((YearMonth(2027, 1),))
    same_day = generate_settlement_schedule(
        (date(2027, 1, 31),) * 2, contract_id="A", payment_leg_ids=("fixed", "floating")
    )
    assert len({e.event_id for e in same_day.events}) == 2
    with pytest.raises(ValueError, match="payment_leg_id"):
        generate_settlement_schedule((date(2027, 1, 31),) * 2, contract_id="A")


def test_production_convenience_paths_require_terms_and_enforce_named_rule():
    with pytest.raises(ValueError, match="Specify"):
        resolve_invoice_due_date(YearMonth(2027, 1))
    with pytest.raises(ValueError, match="Explicit settlement terms"):
        generate_periodic_swap_settlement_schedule((YearMonth(2027, 1),))
    spec = SettlementRuleSpec(
        "TEST.INVOICE",
        event_type="physical_invoice_due",
        anchor_kind="end_of_delivery_month",
        payment_calendar_id="BANK.TEST",
        lag_rule=SettlementLagRule(offset=3),
    )
    assert resolve_invoice_due_date(
        YearMonth(2027, 1), spec=spec, payment_calendar=_bank_definition("BANK.TEST")
    ).due_date == date(2027, 2, 3)
    with pytest.raises(InvalidCalendarError, match="identity"):
        resolve_invoice_due_date(
            YearMonth(2027, 1),
            spec=spec,
            payment_calendar=_bank_definition("BANK.OTHER"),
        )
    assert generate_periodic_swap_settlement_schedule(
        (YearMonth(2027, 1),),
        spec=spec,
        contract_id="A",
        payment_calendar=_bank_definition("BANK.TEST"),
    ).due_dates == (date(2027, 2, 3),)
