"""Selected primary-source cases through session, lifecycle and pricing APIs.

The fixture's publication instant is unknown. KNOWN below is an explicitly
synthetic availability assumption for this executable example, never imported
as the source's publication timestamp or represented as historical verification.
"""

import json
from dataclasses import replace
from datetime import date, time, timedelta
from importlib.resources import files

from commodex.core import calendar as cal
from commodex.core.calendar import sessions
from commodex.core.calendar.contract_cycles import ContractListing
from commodex.core.calendar.expiry_rules import (
    ExpiryRuleRegistry,
    build_product_rule_template,
    product_rule_context,
)
from commodex.core.calendar.lifecycle.types import (
    ContractReference,
    ExternalEventRecord,
    LifecycleContext,
)
from commodex.core.calendar.serialisation import dumps, loads
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarProvenance,
    UTCTimestamp,
    WeekMask,
    YearMonth,
)


def ts(value):
    return UTCTimestamp.from_iso(value)


KNOWN = ts("2026-12-11T00:00:00Z")


def fixture():
    return json.loads(
        files("commodex.core.calendar")
        .joinpath("reference_data", "verification_cases", "ice_brent_first_curve.json")
        .read_text(encoding="utf-8")
    )


def session_calendar():
    data = fixture()["rule_parameters"]
    source = CalendarProvenance(
        "Explicit research reconstruction of selected ICE source cases",
        published_at=KNOWN,
        status="confirmed",
        notes=(
            "Synthetic availability assumption; source publication instant unknown.",
        ),
    )

    def template(monday=False, settlement=None):
        start, end = settlement or (
            data["regular_settlement_start"],
            data["regular_settlement_end"],
        )
        return (
            sessions.SessionTemplate(
                "monday" if monday else "regular",
                time.fromisoformat(
                    data["sunday_open"] if monday else data["regular_open"]
                ),
                time.fromisoformat(data["regular_close"]),
                open_day_offset=-1 if monday else 0,
                applicable_weekdays=WeekMask(
                    (True, False, False, False, False, False, False)
                )
                if monday
                else WeekMask((False, True, True, True, True, False, False)),
            ),
            sessions.SessionTemplate(
                "settlement",
                time.fromisoformat(start),
                time.fromisoformat(end),
                is_settlement_window=True,
            ),
        )

    templates = (template(True)[0], *template())
    overrides = tuple(
        sessions.SessionOverride(
            "ICE.BRENT.SOURCE_CASES",
            date.fromisoformat(day),
            closed=True,
            provenance=source,
        )
        for day in data["closures"]
    )
    overrides += tuple(
        sessions.SessionOverride(
            "ICE.BRENT.SOURCE_CASES",
            date.fromisoformat(row["date"]),
            templates=tuple(
                replace(t, applicable_weekdays=WeekMask.MON_FRI)
                for t in template(True, (row["start"], row["end"]))
            ),
            provenance=source,
        )
        for row in data["settlement_overrides"]
    )
    return sessions.SessionCalendar(
        "ICE.BRENT.SOURCE_CASES",
        data["timezone"],
        (sessions.SessionSchedule(templates, provenance=source),),
        overrides=overrides,
        valid_from=date(2027, 1, 1),
        valid_to=date(2027, 1, 31),
    )


def test_selected_primary_source_sessions_closure_overnight_and_special_settlement():
    calendar = session_calendar()
    for case in fixture()["cases"]:
        result = sessions.get_session(
            calendar, date.fromisoformat(case["trade_date"]), as_of=KNOWN
        )
        if case.get("closed"):
            assert result is None
            continue
        assert result.open_time == ts(case["open"])
        assert result.close_time == ts(case["close"])
        assert result.settlement_windows[0].start == ts(case["settlement_start"])
        assert result.settlement_windows[0].end == ts(case["settlement_end"])
        assert loads(dumps(result)) == result
    assert sessions.trade_date_for_timestamp(
        calendar, ts("2027-01-03T23:30:00Z"), as_of=KNOWN
    ) == date(2027, 1, 4)


def test_source_linked_lifecycle_cutoff_drives_listed_m1_roll():
    from commodex.core.calendar import contract_dates as lifecycle

    case = fixture()["cases"][-1]
    calendar = session_calendar()
    session = sessions.get_session(calendar, date(2027, 1, 29), as_of=KNOWN)
    product = "ICE.BRENT.SOURCE_CASES"
    template = build_product_rule_template(
        "ice_brent",
        product_id=product,
        calendar_id="EXAMPLE.BASIS",
        published_at=KNOWN,
        recorded_at=KNOWN,
    )
    contract = ContractReference("ICE.BRENT.MAR27", product, YearMonth(2027, 3))
    registry = ExpiryRuleRegistry()
    registry.register_many(
        rules=template.rules, definitions=(template.definition,), contracts=(contract,)
    )
    basis = CalendarDefinition(
        "EXAMPLE.BASIS",
        "Explicit research weekday basis",
        "business",
        "Europe/London",
        WeekMask.MON_FRI,
        (),
        (),
        (),
        date(2026, 1, 1),
        None,
        "fixture",
        provenance=CalendarProvenance(
            "Synthetic availability and narrow date basis",
            published_at=KNOWN,
            status="confirmed",
        ),
    )
    key = product + ":final_settlement_window_end"
    context = LifecycleContext(
        calendars={"EXAMPLE.BASIS": basis},
        rule_context=product_rule_context(),
        cutoff_values={
            key: ExternalEventRecord(
                key, session.settlement_windows[0].end, KNOWN, KNOWN
            )
        },
    )
    result = lifecycle.get_contract_lifecycle(
        contract, registry=registry, context=context, as_of=KNOWN, strict=False
    )
    expiry = lifecycle.get_last_trade_timestamp(result)
    assert lifecycle.get_last_trade_date(result) == date.fromisoformat(
        case["last_trade_date"]
    )
    assert expiry == ts(case["last_trade_timestamp"])
    chain = tuple(
        ContractListing(
            "ICE.BRENT." + str(month),
            product,
            "ICE.FUTURES.EUROPE",
            YearMonth(2027, month),
            KNOWN,
            KNOWN,
            expiry if month == 3 else ts("2027-02-26T19:30:00Z"),
            "listed",
            "SOURCE_CASES",
            "1",
            KNOWN,
            False,
            (),
        )
        for month in (3, 4)
    )
    profile = cal.PricingPeriodProfile(
        "EXAMPLE.FIRST_CURVE",
        "Europe/London",
        published_at=KNOWN,
        recorded_at=KNOWN,
        monthly_resolution="listed",
    )
    before = cal.PricingPeriodContext(
        expiry - timedelta(microseconds=1),
        expiry,
        period_profile=profile,
        contract_chain=chain,
        strict=False,
    )
    assert cal.resolve_pricing_period("M1", context=before).tenor == YearMonth(2027, 3)
    assert cal.resolve_pricing_period(
        "M1", context=replace(before, reference_timestamp=expiry)
    ).tenor == YearMonth(2027, 4)
