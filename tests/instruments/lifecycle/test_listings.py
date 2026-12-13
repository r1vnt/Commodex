"""Unit and integration tests for commodex.instruments.lifecycle.listings (Section 6)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from decimal import Decimal
import pytest

from commodex.core.calendar.enums import CalendarType
from commodex.core.calendar.types import (
    CalendarDefinition,
    CalendarProvenance,
    HolidayRule,
    SessionTemplate,
    WeekMask,
    YearMonth,
)
from commodex.instruments.lifecycle.enums import LifecycleEventStatus, LifecycleEventType
from commodex.instruments.lifecycle.listings import (
    ListedContractSeries,
    ListingHorizonKind,
    ListingHorizonRule,
    ListingKind,
    ListingRecord,
    ListingStatus,
    activate_series,
    check_listing_eligibility,
    confirm_first_trade,
    confirm_listing,
    delist_instrument,
    discontinue_product,
    launch_product,
    migrate_listing_to_replacement,
    project_listing,
    project_listing_horizon,
    relist_instrument,
    replace_product,
    schedule_first_trade,
    suspend_listing,
    validate_contract_series,
    validate_listing,
)


def _cal() -> CalendarDefinition:
    return CalendarDefinition(
        calendar_id="LIST_CAL",
        name="Listing Calendar",
        calendar_type=CalendarType.EXCHANGE,
        timezone="UTC",
        weekmask=WeekMask.MON_FRI,
        holiday_rules=(HolidayRule(name="New Year", month=1, day=1),),
        session_templates=(
            SessionTemplate(
                name="reg",
                open_local=time(8, 0),
                close_local=time(17, 0),
                applicable_weekdays=WeekMask.MON_FRI,
            ),
        ),
        overrides=(),
        valid_from=date(2020, 1, 1),
        valid_to=date(2030, 12, 31),
        version="1.0.0",
        provenance=CalendarProvenance(source="synthetic"),
    )


def test_section_6_2_full_listing_lifecycle_and_projected_vs_confirmed_guard() -> None:
    cal = _cal()
    # 1. Product launch
    launch = launch_product(
        product_id="SYNTH_OIL",
        venue_id="SYNTH_EX",
        launch_date=date(2026, 11, 1),
        specification_version="1.0.0",
        source_id="exchange_circular_01",
    )
    assert launch.event is not None and launch.event.event_type is LifecycleEventType.CREATION

    # 2. Projected listing is NOT confirmed and CANNOT be activated or traded!
    proj_res = project_listing(
        instrument_id="COMMODEX:SYNTH_OIL:2027M06",
        product_id="SYNTH_OIL",
        venue_id="SYNTH_EX",
        projected_listing_date=date(2026, 12, 1),
        contract_month=YearMonth(2027, 6),
        specification_version="1.0.0",
    )
    assert proj_res.record.status is ListingStatus.PROJECTED
    assert proj_res.record.is_confirmed is False
    assert proj_res.event.status is LifecycleEventStatus.PROJECTED
    assert check_listing_eligibility(proj_res.record, as_of_date=date(2026, 12, 1)).eligible is False
    with pytest.raises(ValueError, match="unconfirmed/projected"):
        activate_series(proj_res.record, activated_at=date(2026, 12, 1), source_id="ops")

    # 3. Confirm listing -> Schedule & confirm first trade -> Activate series
    conf_res = confirm_listing(
        proj_res.record,
        confirmed_listing_date=date(2026, 12, 1),
        source_id="exchange_feed",
        published_at=datetime(2026, 12, 1, 7, 0, tzinfo=UTC),
    )
    assert conf_res.record.is_confirmed is True
    assert conf_res.record.status is ListingStatus.LISTED_CONFIRMED

    ftd_sched = schedule_first_trade(conf_res.record, first_trade_date=date(2026, 12, 2), trading_calendar=cal)
    assert ftd_sched.record.first_trade_date == date(2026, 12, 2)
    ftd_obs = confirm_first_trade(ftd_sched.record, occurred_at=date(2026, 12, 2), source_id="exchange_feed")
    act_res = activate_series(ftd_obs.record, activated_at=datetime(2026, 12, 2, 8, 0, tzinfo=UTC), source_id="exchange_feed")
    assert act_res.record.status is ListingStatus.ACTIVE
    assert check_listing_eligibility(act_res.record, as_of_date=date(2026, 12, 1)).eligible is False  # before FTD
    assert check_listing_eligibility(act_res.record, as_of_date=date(2026, 12, 2)).eligible is True

    # 4. Temporary suspension -> Relisting -> Delisting
    susp_res = suspend_listing(
        act_res.record,
        suspended_at=datetime(2027, 2, 10, 11, 0, tzinfo=UTC),
        reason="Circuit breaker review",
        source_id="exchange_market_ops",
    )
    assert susp_res.record.status is ListingStatus.SUSPENDED
    assert check_listing_eligibility(susp_res.record, as_of_date=date(2027, 2, 10)).eligible is False

    relist_res = relist_instrument(
        susp_res.record,
        relisted_at=datetime(2027, 2, 10, 14, 0, tzinfo=UTC),
        source_id="exchange_market_ops",
    )
    assert relist_res.record.status is ListingStatus.RELISTED
    assert check_listing_eligibility(relist_res.record, as_of_date=date(2027, 2, 10)).eligible is True

    delist_res = delist_instrument(
        relist_res.record,
        delisted_date=date(2027, 6, 1),
        reason="Natural maturity delisting",
        source_id="exchange_feed",
        is_natural_expiry=True,
    )
    assert delist_res.record.status is ListingStatus.DELISTED
    assert check_listing_eligibility(delist_res.record, as_of_date=date(2027, 6, 1)).eligible is False

    # 5. Product discontinuation & replacement
    disc = discontinue_product(
        product_id="SYNTH_OIL",
        effective_date=date(2027, 3, 1),
        reason="Contract migrated to new sulphur grade",
        source_id="exchange_notice_99",
    )
    assert disc.allows_new_series_on(date(2027, 2, 1)) is True
    assert disc.allows_new_series_on(date(2027, 4, 1)) is False

    # Validation catches projecting a new series on a discontinued product
    new_proj = project_listing(
        instrument_id="COMMODEX:SYNTH_OIL:2028M01",
        product_id="SYNTH_OIL",
        projected_listing_date=date(2027, 4, 1),
        contract_month=YearMonth(2028, 1),
    ).record
    val = validate_listing(new_proj, discontinuation=disc)
    assert any(i.code == "LC_LIST_DISCONTINUED_PRODUCT" for i in val.issues)

    repl = replace_product(
        old_product_id="SYNTH_OIL",
        new_product_id="SYNTH_OIL_V2",
        migration_date=date(2027, 3, 15),
        new_specification_version="2.0.0",
        reason="Updated API/sulphur specification",
        source_id="exchange_notice_100",
    )
    migrated = migrate_listing_to_replacement(act_res.record, repl)
    assert migrated.status is ListingStatus.REPLACED
    assert migrated.replacement_product_id == "SYNTH_OIL_V2"
    assert validate_listing(migrated).is_valid is True


def test_section_6_3_all_ten_dynamic_listing_horizons_and_contract_series() -> None:
    cal = _cal()
    ref = date(2027, 1, 1)

    # 1. Monthly (serial)
    m_recs = project_listing_horizon(
        ListingHorizonRule(rule_id="H.MON", horizon_kind=ListingHorizonKind.MONTHLY, count=6, listing_kind=ListingKind.SERIAL),
        product_id="CL",
        reference_date=ref,
    )
    assert len(m_recs) == 6 and all(not r.is_confirmed and r.status is ListingStatus.PROJECTED for r in m_recs)

    # 2. Quarterly
    q_recs = project_listing_horizon(
        ListingHorizonRule(rule_id="H.QTR", horizon_kind=ListingHorizonKind.QUARTERLY, count=4),
        product_id="CL",
        reference_date=ref,
    )
    assert [r.contract_month for r in q_recs] == [YearMonth(2027, 3), YearMonth(2027, 6), YearMonth(2027, 9), YearMonth(2027, 12)]

    # 3. Calendar-year (deferred)
    cal_recs = project_listing_horizon(
        ListingHorizonRule(rule_id="H.CAL", horizon_kind=ListingHorizonKind.CALENDAR_YEAR, count=3),
        product_id="PWR",
        reference_date=ref,
    )
    assert [r.season_label for r in cal_recs] == ["CAL2028", "CAL2029", "CAL2030"]

    # 4. Seasonal (Summer/Winter)
    seas_recs = project_listing_horizon(
        ListingHorizonRule(rule_id="H.SEAS", horizon_kind=ListingHorizonKind.SEASONAL, count=4),
        product_id="GAS",
        reference_date=ref,
    )
    assert [r.season_label for r in seas_recs] == ["SUMMER_2027", "WINTER_2027", "SUMMER_2028", "WINTER_2028"]

    # 5. Rolling daily (business days via Core Calendar — skips Jan 1 holiday + weekend)
    daily_recs = project_listing_horizon(
        ListingHorizonRule(rule_id="H.DAY", horizon_kind=ListingHorizonKind.ROLLING_DAILY, count=3),
        product_id="GAS",
        reference_date=date(2027, 1, 1),
        calendar=cal,
    )
    assert [r.prompt_date for r in daily_recs] == [date(2027, 1, 4), date(2027, 1, 5), date(2027, 1, 6)]

    # 6. Rolling weekly
    wk_recs = project_listing_horizon(
        ListingHorizonRule(rule_id="H.WK", horizon_kind=ListingHorizonKind.ROLLING_WEEKLY, count=4),
        product_id="PWR",
        reference_date=date(2027, 1, 4),
    )
    assert len(wk_recs) == 4 and wk_recs[1].prompt_date == date(2027, 1, 11)

    # 7. Irregular prompts
    irr_recs = project_listing_horizon(
        ListingHorizonRule(
            rule_id="H.IRR",
            horizon_kind=ListingHorizonKind.IRREGULAR_PROMPT,
            irregular_prompts=(date(2027, 4, 14), date(2027, 7, 21)),
        ),
        product_id="CU",
        reference_date=ref,
    )
    assert [r.prompt_date for r in irr_recs] == [date(2027, 4, 14), date(2027, 7, 21)]

    # 8 & 9. Underlying-linked & Option strikes (only generated for confirmed underlyings, never unconfirmed projected ones!)
    confirmed_und = confirm_listing(
        m_recs[0],
        confirmed_listing_date=date(2027, 1, 1),
        source_id="exchange_feed",
    ).record
    und_linked = project_listing_horizon(
        ListingHorizonRule(rule_id="H.UND", horizon_kind=ListingHorizonKind.UNDERLYING_LINKED),
        product_id="CL_CAL_OPT",
        reference_date=ref,
        available_underlyings=(confirmed_und, m_recs[1]),  # m_recs[1] is unconfirmed -> skipped!
    )
    assert len(und_linked) == 1 and und_linked[0].underlying_instrument_id == confirmed_und.instrument_id

    opt_strikes = project_listing_horizon(
        ListingHorizonRule(
            rule_id="H.STRIKES",
            horizon_kind=ListingHorizonKind.OPTION_STRIKES,
            strikes=(Decimal("70"), Decimal("75"), Decimal("80")),
        ),
        product_id="CL_OPT",
        reference_date=ref,
        available_underlyings=(confirmed_und, m_recs[1]),
    )
    assert len(opt_strikes) == 3 and {r.strike for r in opt_strikes} == {Decimal("70"), Decimal("75"), Decimal("80")}

    # 10. Explicit external contract list (confirmed when explicitly attested by external source)
    ext_recs = project_listing_horizon(
        ListingHorizonRule(
            rule_id="H.EXT",
            horizon_kind=ListingHorizonKind.EXTERNAL_LIST,
            external_instrument_ids=("COMMODEX:CL:EXT1", "COMMODEX:CL:EXT2"),
            external_confirmed=True,
            external_source_id="exchange_master_file",
        ),
        product_id="CL",
        reference_date=ref,
    )
    assert len(ext_recs) == 2 and all(r.is_confirmed for r in ext_recs)

    # ListedContractSeries cleanly separates projected vs confirmed vs active records
    series = ListedContractSeries(product_id="CL", records=(*ext_recs, m_recs[2]))
    assert len(series.confirmed_listings) == 2
    assert len(series.projected_listings) == 1
    assert validate_contract_series(series).is_valid is True
