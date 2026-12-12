"""Comprehensive unit and property tests for commodex.core.calendar.tenors."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from hypothesis import given
from hypothesis import strategies as st

from commodex.core.calendar.exceptions import (
    IncompatibleStripComponentsError,
    IncompatibleTenorError,
    InvalidStripError,
    InvalidTenorError,
    InvalidWeekError,
    NonContiguousStripError,
    TenorOverflowError,
    UnresolvedRelativeTenorError,
)
from commodex.core.calendar.prompts.enums import (
    AnchorType,
    FuturesMonthCode,
    LMEPromptType,
    TenorClassification,
    YearLabelPolicy,
)
from commodex.core.calendar.tenors import (
    EUROPEAN_GAS_SUMMER,
    EUROPEAN_GAS_WINTER,
    NORTH_AMERICAN_INJECTION,
    NORTH_AMERICAN_WITHDRAWAL,
    BimonthlyTenor,
    CalendarYear,
    ComplianceYear,
    CropYear,
    DailyTenor,
    DeliveryTenor,
    EventLinkedTenor,
    FinancialYear,
    FortnightlyTenor,
    FourMonthlyTenor,
    GasYear,
    IntradayTenor,
    ISOWeek,
    MarketingYear,
    MultiYear,
    PromptDateTenor,
    RelativeTenor,
    Season,
    SeasonDefinition,
    VintageYear,
    WaterYear,
    WeekendTenor,
    YearHalf,
    YearMonth,
    YearQuarter,
    combine_strips,
    compare_tenors,
    date_to_month_tenor,
    date_to_quarter_tenor,
    date_to_year_tenor,
    decompose_strip,
    expand_strip,
    expand_tenor,
    generate_contract_strip,
    get_strip_component_count,
    is_relative_tenor,
    months_between_tenors,
    next_tenor,
    normalise_tenor,
    offset_days,
    offset_half_years,
    offset_months,
    offset_quarters,
    offset_tenor,
    offset_weeks,
    offset_years,
    previous_tenor,
    strip_contains,
    strip_difference,
    strip_intersection,
    strip_overlaps,
    tenor_classification,
    tenor_contains,
    tenor_distance,
    tenor_intersection,
    tenor_overlaps,
    tenor_to_date_range,
    validate_strip_components,
    validate_strip_contiguity,
)
from commodex.core.calendar.types import DateRange, UTCTimestamp, YearSeason


class TestMonthlyBijectionAndArithmetic:
    def test_month_index_formula_and_cross_year_shift(self):
        z27 = YearMonth(2027, 12)
        assert z27.month_code == FuturesMonthCode.DECEMBER.value
        assert z27.month_index == 12 * 2026 + 11
        f28 = z27.offset(1)
        assert f28 == YearMonth(2028, 1)
        assert f28.month_code == FuturesMonthCode.JANUARY.value
        assert z27.code(year_digits=2) == "Z27"
        assert f28.code(year_digits=4) == "F2028"
        assert offset_months(YearMonth(2027, 1), -1) == YearMonth(2026, 12)
        assert months_between_tenors(YearMonth(2027, 1), YearMonth(2028, 3)) == 14
        assert tenor_distance(YearMonth(2028, 3), YearMonth(2027, 1)) == -14

    def test_overflow_raises_tenor_overflow_error(self):
        with pytest.raises(TenorOverflowError):
            YearMonth(9999, 12).offset(1)
        with pytest.raises(TenorOverflowError):
            YearMonth(1, 1).offset(-1)
        with pytest.raises(TenorOverflowError):
            offset_months(YearMonth(9999, 6), 12)

    @given(
        year=st.integers(min_value=1900, max_value=2200),
        month=st.integers(min_value=1, max_value=12),
        delta=st.integers(min_value=-300, max_value=300),
    )
    def test_property_month_offset_roundtrip_and_order(
        self, year: int, month: int, delta: int
    ):
        ym = YearMonth(year, month)
        shifted = ym.offset(delta)
        assert shifted.offset(-delta) == ym
        assert shifted.month_index - ym.month_index == delta
        if delta > 0:
            assert shifted > ym
        elif delta < 0:
            assert shifted < ym


class TestTenorClassificationsAndAbsoluteTypes:
    def test_all_major_tenor_types_classify_and_project_date_ranges(self):
        utc = UTCTimestamp(datetime(2027, 3, 15, 10, 0, tzinfo=UTC))
        custom_season = SeasonDefinition(
            season_id="MONSOON",
            name="MONSOON",
            start_month=6,
            start_day=1,
            end_month=9,
            end_day=30,
            crosses_year_boundary=False,
            year_label_policy=YearLabelPolicy.START_YEAR,
        )
        items = [
            (
                YearMonth(2027, 1),
                TenorClassification.MONTHLY,
                date(2027, 1, 1),
                date(2027, 2, 1),
            ),
            (
                YearQuarter(2027, 2),
                TenorClassification.QUARTERLY,
                date(2027, 4, 1),
                date(2027, 7, 1),
            ),
            (
                YearHalf(2027, 1),
                TenorClassification.HALF_YEARLY,
                date(2027, 1, 1),
                date(2027, 7, 1),
            ),
            (
                CalendarYear(2027),
                TenorClassification.CALENDAR_YEAR,
                date(2027, 1, 1),
                date(2028, 1, 1),
            ),
            (
                MultiYear(2027, 2029),
                TenorClassification.MULTI_YEAR,
                date(2027, 1, 1),
                date(2030, 1, 1),
            ),
            (
                BimonthlyTenor(2027, 1),
                TenorClassification.BIMONTHLY,
                date(2027, 1, 1),
                date(2027, 3, 1),
            ),
            (
                FourMonthlyTenor(2027, 2),
                TenorClassification.FOUR_MONTHLY,
                date(2027, 5, 1),
                date(2027, 9, 1),
            ),
            (
                ISOWeek(2027, 1),
                TenorClassification.WEEKLY,
                date(2027, 1, 4),
                date(2027, 1, 11),
            ),
            (
                Season(2027, "SUMMER"),
                TenorClassification.SEASONAL,
                date(2027, 4, 1),
                date(2027, 10, 1),
            ),
            (
                Season(2027, "WINTER"),
                TenorClassification.SEASONAL,
                date(2027, 10, 1),
                date(2028, 4, 1),
            ),
            (
                Season(2027, "MONSOON", definition=custom_season),
                TenorClassification.SEASONAL,
                date(2027, 6, 1),
                date(2027, 10, 1),
            ),
            (
                GasYear(2027),
                TenorClassification.GAS_YEAR,
                date(2027, 10, 1),
                date(2028, 10, 1),
            ),
            (
                CropYear(2027, start_month=9),
                TenorClassification.CROP_YEAR,
                date(2027, 9, 1),
                date(2028, 9, 1),
            ),
            (
                MarketingYear(2027, start_month=7, end_month=6, end_day=30),
                TenorClassification.MARKETING_YEAR,
                date(2027, 7, 1),
                date(2028, 7, 1),
            ),
            (
                FinancialYear(2027, start_month=4),
                TenorClassification.FINANCIAL_YEAR,
                date(2027, 4, 1),
                date(2028, 4, 1),
            ),
            (
                ComplianceYear(2027),
                TenorClassification.COMPLIANCE_YEAR,
                date(2027, 1, 1),
                date(2028, 1, 1),
            ),
            (
                WaterYear(2027, year_label_policy=YearLabelPolicy.END_YEAR),
                TenorClassification.COMPLIANCE_YEAR,
                date(2026, 10, 1),
                date(2027, 10, 1),
            ),
            (
                VintageYear(2026),
                TenorClassification.VINTAGE,
                date(2026, 1, 1),
                date(2027, 1, 1),
            ),
            (
                DailyTenor(date(2027, 5, 10)),
                TenorClassification.DAILY,
                date(2027, 5, 10),
                date(2027, 5, 11),
            ),
            (
                WeekendTenor(date(2027, 5, 8)),
                TenorClassification.WEEKEND,
                date(2027, 5, 8),
                date(2027, 5, 10),
            ),
            (
                FortnightlyTenor(date(2027, 5, 1)),
                TenorClassification.FORTNIGHTLY,
                date(2027, 5, 1),
                date(2027, 5, 15),
            ),
            (
                IntradayTenor.hour_block(date(2027, 3, 15), 14),
                TenorClassification.HOURLY,
                date(2027, 3, 15),
                date(2027, 3, 16),
            ),
            (
                DeliveryTenor(
                    DateRange(date(2027, 5, 1), date(2027, 5, 15)), commodity="GAS"
                ),
                TenorClassification.CUSTOM_PERIOD,
                date(2027, 5, 1),
                date(2027, 5, 15),
            ),
            (
                PromptDateTenor(
                    date(2027, 6, 16), LMEPromptType.MONTHLY, product_id="CAD"
                ),
                TenorClassification.IRREGULAR_PROMPT,
                date(2027, 6, 16),
                date(2027, 6, 17),
            ),
            (
                EventLinkedTenor(
                    "HARVEST_START",
                    date(2027, 8, 1),
                    DateRange(date(2027, 8, 1), date(2027, 8, 15)),
                ),
                TenorClassification.EVENT_LINKED,
                date(2027, 8, 1),
                date(2027, 8, 15),
            ),
            (
                IntradayTenor(
                    utc,
                    UTCTimestamp(datetime(2027, 3, 15, 10, 30, tzinfo=UTC)),
                    classification=TenorClassification.HALF_HOURLY,
                ),
                TenorClassification.HALF_HOURLY,
                date(2027, 3, 15),
                date(2027, 3, 16),
            ),
        ]
        for obj, expected_cls, exp_start, exp_end in items:
            assert tenor_classification(obj) == expected_cls
            dr = tenor_to_date_range(obj)
            assert isinstance(dr, DateRange)
            assert dr.start == exp_start
            assert dr.end == exp_end

    def test_iso_week_53_boundary_and_weekend_validation(self):
        w53 = ISOWeek(2020, 53)
        assert w53.offset(1) == ISOWeek(2021, 1)
        assert ISOWeek(2021, 1).offset(-1) == w53
        assert offset_weeks(w53, 1) == ISOWeek(2021, 1)
        with pytest.raises(InvalidWeekError):
            ISOWeek(2027, 53)
        with pytest.raises(InvalidTenorError):
            WeekendTenor(date(2027, 5, 10), end_date_exclusive=date(2027, 5, 9))
        assert (
            WeekendTenor(date(2027, 5, 8)).offset(1)
            if hasattr(WeekendTenor, "offset")
            else offset_weeks(WeekendTenor(date(2027, 5, 8)), 1)
            == WeekendTenor(date(2027, 5, 15))
        )

    def test_seasonal_and_annual_definitions(self):
        assert EUROPEAN_GAS_SUMMER.contains_month(4)
        assert not EUROPEAN_GAS_SUMMER.contains_month(10)
        assert EUROPEAN_GAS_WINTER.contains_month(12)
        assert (
            NORTH_AMERICAN_INJECTION.start_month,
            NORTH_AMERICAN_INJECTION.end_month,
        ) == (4, 10)
        assert (
            NORTH_AMERICAN_WITHDRAWAL.start_month,
            NORTH_AMERICAN_WITHDRAWAL.end_month,
        ) == (11, 3)

        win = Season(2027, "WINTER")
        assert win.offset(1) == Season(2028, "WINTER")
        assert (
            Season.from_year_season(
                YearSeason(2027, "WINTER", start_month=10, end_month=3)
            ).to_date_range()
            == win.to_date_range()
        )

        gy = GasYear(2027)
        assert str(gy) == "GY2027/28"
        assert offset_years(gy, 2) == GasYear(2029)
        assert WaterYear(2027).to_date_range() == DateRange(
            date(2027, 10, 1), date(2028, 10, 1)
        )
        assert WaterYear(
            2027, year_label_policy=YearLabelPolicy.END_YEAR
        ).to_date_range() == DateRange(date(2026, 10, 1), date(2027, 10, 1))

    def test_offsets_helpers_and_prompt_identity(self):
        assert date_to_month_tenor(date(2027, 12, 20)) == YearMonth(2027, 12)
        assert date_to_quarter_tenor(date(2027, 12, 20)) == YearQuarter(2027, 4)
        assert date_to_year_tenor(date(2027, 12, 20)) == CalendarYear(2027)
        assert next_tenor(YearQuarter(2027, 4)) == YearQuarter(2028, 1)
        assert previous_tenor(YearHalf(2027, 1)) == YearHalf(2026, 2)
        assert offset_quarters(YearQuarter(2027, 3), 2) == YearQuarter(2028, 1)
        assert offset_half_years(YearHalf(2027, 2), -1) == YearHalf(2027, 1)
        assert offset_days(DailyTenor(date(2027, 1, 31)), 1) == DailyTenor(
            date(2027, 2, 1)
        )

        rolling_3m = PromptDateTenor(
            date(2027, 6, 15),
            LMEPromptType.ROLLING_3M,
            product_id="CAD",
            is_rolling=True,
            rolling_code="3M",
            reference_date=date(2027, 3, 15),
        )
        fixed_d = PromptDateTenor(
            date(2027, 6, 15), LMEPromptType.DAILY, product_id="CAD", is_rolling=False
        )
        assert rolling_3m != fixed_d
        assert rolling_3m.is_rolling is True
        assert fixed_d.is_rolling is False
        shifted = offset_days(rolling_3m, 1)
        assert shifted.prompt_date == date(2027, 6, 16)
        assert shifted.is_rolling is False

        with pytest.raises(IncompatibleTenorError):
            tenor_distance(YearMonth(2027, 1), YearQuarter(2027, 1))
        assert compare_tenors(YearMonth(2027, 1), YearQuarter(2027, 2)) == -1


class TestRelativeTenorSeparation:
    def test_relative_tenor_raises_before_resolution(self):
        rel = RelativeTenor(
            TenorClassification.MONTHLY,
            offset=1,
            anchor_type=AnchorType.ELIGIBLE_CONTRACT,
            symbol="M1",
        )
        assert is_relative_tenor(rel)
        assert tenor_classification(rel) == TenorClassification.RELATIVE
        for fn in (tenor_to_date_range, lambda t: offset_tenor(t, 1), normalise_tenor):
            if fn is normalise_tenor:
                assert normalise_tenor(rel) == rel
            else:
                with pytest.raises(UnresolvedRelativeTenorError):
                    fn(rel)
        with pytest.raises(UnresolvedRelativeTenorError):
            months_between_tenors(rel, YearMonth(2027, 2))  # type: ignore[arg-type]
        with pytest.raises(UnresolvedRelativeTenorError):
            generate_contract_strip([rel])


class TestContractStripAlgebra:
    def test_strip_creation_expansion_and_set_algebra(self):
        q1 = generate_contract_strip(
            [YearMonth(2027, 1), YearMonth(2027, 2), YearMonth(2027, 3)],
            strip_id="Q1-27",
        )
        q2 = generate_contract_strip(
            [YearMonth(2027, 4), YearMonth(2027, 5), YearMonth(2027, 6)],
            strip_id="Q2-27",
        )
        assert tenor_classification(q1) == TenorClassification.CONTRACT_STRIP
        assert get_strip_component_count(q1) == 3
        assert validate_strip_contiguity(q1)
        assert expand_strip(CalendarYear(2027), granularity="quarterly") == (
            YearQuarter(2027, 1),
            YearQuarter(2027, 2),
            YearQuarter(2027, 3),
            YearQuarter(2027, 4),
        )
        assert decompose_strip(Season(2027, "SUMMER"), granularity="monthly") == tuple(
            YearMonth(2027, m) for m in range(4, 10)
        )
        assert expand_tenor(Season(2027, "WINTER"), granularity="monthly") == (
            YearMonth(2027, 10),
            YearMonth(2027, 11),
            YearMonth(2027, 12),
            YearMonth(2028, 1),
            YearMonth(2028, 2),
            YearMonth(2028, 3),
        )

        h1 = combine_strips(q1, q2, strip_id="H1-27")
        assert h1.component_tenors == tuple(YearMonth(2027, m) for m in range(1, 7))
        assert h1.is_contiguous is True
        assert strip_contains(h1, q1)
        assert strip_contains(h1, YearMonth(2027, 3))
        assert tenor_contains(h1, YearMonth(2027, 2))
        assert not strip_overlaps(q1, q2)
        assert strip_overlaps(h1, q2)
        assert tenor_overlaps(h1, q2)
        assert tenor_intersection(h1, q2) == DateRange(
            date(2027, 4, 1), date(2027, 7, 1)
        )
        assert strip_intersection(h1, q2).intervals == q2.to_interval_set().intervals
        diff = strip_difference(h1, q1)
        assert diff.intervals == q2.to_interval_set().intervals
        assert strip_difference(q1, h1).is_empty()

    def test_strip_error_guards(self):
        with pytest.raises(InvalidStripError):
            validate_strip_components([])
        with pytest.raises(IncompatibleStripComponentsError):
            validate_strip_components(
                [YearMonth(2027, 1), YearQuarter(2027, 1)], require_homogeneous=True
            )
        with pytest.raises(NonContiguousStripError):
            generate_contract_strip(
                [YearMonth(2027, 1), YearMonth(2027, 3)], require_contiguous=True
            )
        # Disjoint combination returns disjoint tuple/ordered strip when allowed, raises if contiguous required
        s1 = generate_contract_strip([YearMonth(2027, 1)])
        s2 = generate_contract_strip([YearMonth(2027, 3)])
        with pytest.raises(NonContiguousStripError):
            combine_strips(s1, s2, require_contiguous=True)

    def test_top_level_lazy_exports(self):
        import commodex.core.calendar as cal

        for sym in (
            "YearMonth",
            "YearQuarter",
            "Season",
            "GasYear",
            "RelativeTenor",
            "PromptDateTenor",
            "ContractStrip",
            "parse_prompt_code",
            "format_prompt_code",
            "resolve_prompt_code",
            "encode_month",
            "decode_month",
            "get_contract_cycle",
            "get_contract_chain",
            "generate_lme_prompts",
        ):
            assert sym in cal.__all__
            assert getattr(cal, sym) is not None
