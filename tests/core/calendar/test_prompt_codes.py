"""Comprehensive unit tests for commodex.core.calendar.prompt_codes and prompts subpackage."""

from __future__ import annotations

from datetime import date

import pytest

from commodex.core.calendar.exceptions import (
    AmbiguousContractYearError,
    AmbiguousPromptCodeError,
    InvalidMonthCodeError,
    InvalidPromptCodeError,
    InvalidYearCodeError,
    MissingResolutionContextError,
    PromptCodeError,
    UnsupportedNotationError,
)
from commodex.core.calendar.prompt_codes import (
    AGRICULTURAL_CYCLES,
    CHINA_MONTHLY,
    ENERGY_EUROPE,
    FUTURES_MONTH_CODES,
    ISO_TEMPORAL,
    LME_PROMPTS,
    STANDARD_FUTURES,
    UNIVERSAL_PROFILE,
    AnchorType,
    FuturesMonthCode,
    LMEPromptType,
    PromptResolutionContext,
    YearResolutionContext,
    YearResolutionExplanation,
    YearResolutionPolicy,
    clear_prompt_parse_cache,
    compare_month_codes,
    decode_month,
    decode_year,
    encode_month,
    encode_year,
    explain_prompt_resolution,
    explain_year_resolution,
    format_prompt_code,
    generate_month_codes,
    get_candidate_years,
    get_notation_profile,
    get_prompt_candidates,
    is_valid_month_code,
    month_code_to_name,
    month_code_to_number,
    month_codes_between,
    month_name_to_code,
    month_number_to_code,
    next_month_code,
    normalise_month_code,
    normalise_prompt_code,
    offset_month_code,
    parse_month_code,
    parse_prompt_code,
    previous_month_code,
    resolve_contract_year,
    resolve_four_digit_year,
    resolve_prompt_code,
    resolve_single_digit_year,
    resolve_two_digit_year,
    validate_month_code,
    validate_prompt_code,
    validate_year_code,
)
from commodex.core.calendar.tenors import (
    CalendarYear,
    ContractStrip,
    CustomTenor,
    DailyTenor,
    GasYear,
    IntradayTenor,
    ISOWeek,
    MultiYear,
    PromptDateTenor,
    RelativeTenor,
    Season,
    VintageYear,
    YearHalf,
    YearMonth,
    YearQuarter,
)


class TestFuturesMonthCodes:
    def test_bidirectional_canonical_month_table_and_aliases(self):
        expected = list("FGHJKMNQUVXZ")
        assert list(FUTURES_MONTH_CODES) == expected
        for num, code in enumerate(expected, start=1):
            assert encode_month(num) == code
            assert decode_month(code) == num
            assert month_number_to_code(num) == FuturesMonthCode.from_code(code)
            assert month_code_to_number(code) == num
            assert is_valid_month_code(code)

        # Month names / abbreviations / zero-padded strings
        assert encode_month("January") == "F"
        assert encode_month("aug") == "Q"
        assert encode_month("08") == "Q"
        assert decode_month("Jan") == 1
        assert month_name_to_code("December") == FuturesMonthCode.DECEMBER
        assert month_code_to_name("Z") == "December"
        assert normalise_month_code(" f ") == "F"
        assert validate_month_code("k") == FuturesMonthCode.MAY
        assert parse_month_code("F27", reference_date=date(2025, 1, 1)) == YearMonth(
            2027, 1
        )
        assert validate_month_code("M") == FuturesMonthCode.JUNE

    def test_month_code_errors_and_case_sensitivity(self):
        for bad in ("I", "O", "P", "R", "Y", "L", "", 0, 13):
            with pytest.raises(InvalidMonthCodeError):
                decode_month(bad) if isinstance(bad, str) else encode_month(bad)
        assert not is_valid_month_code("I")
        with pytest.raises(InvalidMonthCodeError):
            decode_month("f", case_sensitive=True)
        with pytest.raises(InvalidMonthCodeError):
            encode_month("jan", case_sensitive=True)

    def test_month_code_arithmetic(self):
        assert next_month_code("Z") == FuturesMonthCode.JANUARY
        assert previous_month_code("F") == FuturesMonthCode.DECEMBER
        assert offset_month_code("Z27", 1) == "F28"
        assert offset_month_code("F28", -1) == "Z27"
        assert offset_month_code("F2028", -1) == "Z2027"
        assert compare_month_codes("F", "Z") == -1
        assert compare_month_codes("M", "M") == 0
        assert generate_month_codes("X27", count=4) == ("X27", "Z27", "F28", "G28")
        assert month_codes_between("X27", "G28") == ("X27", "Z27", "F28", "G28")
        assert month_codes_between("F", "H") == (
            FuturesMonthCode.JANUARY,
            FuturesMonthCode.FEBRUARY,
            FuturesMonthCode.MARCH,
        )


class TestContractYearResolution:
    def test_single_and_two_digit_without_context_never_uses_machine_clock(self):
        with pytest.raises(AmbiguousContractYearError):
            resolve_contract_year("7")
        with pytest.raises(MissingResolutionContextError):
            resolve_contract_year("7", policy=YearResolutionPolicy.NEAREST_YEAR)
        with pytest.raises(AmbiguousContractYearError):
            resolve_contract_year("27")
        # 4-digit explicit year requires no reference date
        assert resolve_four_digit_year("2027") == 2027
        assert resolve_contract_year("2027") == 2027

    def test_all_nine_year_resolution_policies(self):
        ctx_2025 = YearResolutionContext(reference_date=date(2025, 6, 1))
        # STRICT rejects ambiguous 1- and 2-digit unless bounded to 1 candidate
        with pytest.raises(AmbiguousContractYearError):
            resolve_contract_year("27", policy=YearResolutionPolicy.STRICT)
        assert (
            resolve_contract_year(
                "27",
                context=YearResolutionContext(
                    minimum_year=2000,
                    maximum_year=2050,
                    policy=YearResolutionPolicy.STRICT,
                ),
            )
            == 2027
        )

        # EXPLICIT_DECADE & EXPLICIT_CENTURY
        assert (
            resolve_contract_year(
                "7",
                context=YearResolutionContext(
                    decade=1990, policy=YearResolutionPolicy.EXPLICIT_DECADE
                ),
            )
            == 1997
        )
        assert (
            resolve_contract_year(
                "27",
                context=YearResolutionContext(
                    century=2000, policy=YearResolutionPolicy.EXPLICIT_CENTURY
                ),
            )
            == 2027
        )

        # NEAREST_YEAR, FUTURE_ONLY, HISTORICAL_ONLY
        assert (
            resolve_single_digit_year(
                "4",
                reference_date=date(2025, 6, 1),
                policy=YearResolutionPolicy.NEAREST_YEAR,
            )
            == 2024
        )
        assert (
            resolve_single_digit_year(
                "4",
                reference_date=date(2025, 6, 1),
                policy=YearResolutionPolicy.FUTURE_ONLY,
            )
            == 2034
        )
        assert (
            resolve_single_digit_year(
                "7",
                reference_date=date(2025, 6, 1),
                policy=YearResolutionPolicy.HISTORICAL_ONLY,
            )
            == 2017
        )

        # ROLLING_WINDOW (historical 1979 vs 2079 classic pivot test)
        assert (
            resolve_two_digit_year(
                "79",
                context=YearResolutionContext(
                    reference_date=date(1985, 1, 1),
                    lookback_years=20,
                    lookahead_years=20,
                    policy=YearResolutionPolicy.ROLLING_WINDOW,
                ),
            )
            == 1979
        )
        assert (
            resolve_two_digit_year(
                "99",
                context=YearResolutionContext(
                    reference_date=date(2001, 1, 1),
                    lookback_years=5,
                    lookahead_years=10,
                    policy=YearResolutionPolicy.ROLLING_WINDOW,
                ),
            )
            == 1999
        )

        # RETURN_CANDIDATES
        cand = get_candidate_years(
            "7",
            YearResolutionContext(
                minimum_year=2000,
                maximum_year=2040,
                policy=YearResolutionPolicy.RETURN_CANDIDATES,
            ),
        )
        assert cand == (2007, 2017, 2027, 2037)
        expl = explain_year_resolution(
            "7", context=ctx_2025, policy=YearResolutionPolicy.FUTURE_ONLY
        )
        assert expl.resolved_year == 2027
        assert expl.expiry_year == 2027

        # LISTED_CONTRACT_ONLY
        assert (
            resolve_contract_year(
                "7",
                context=YearResolutionContext(
                    reference_date=date(2025, 6, 1),
                    listed_years=(2026, 2027, 2028),
                    policy=YearResolutionPolicy.LISTED_CONTRACT_ONLY,
                ),
            )
            == 2027
        )

    def test_delivery_vs_expiry_year_explanation_and_cache_isolation(self):
        # e.g. CL/Brent Jan contract (F27) often expires in Nov/Dec 2026
        expl = explain_year_resolution(
            "27",
            reference_date=date(2025, 6, 1),
            contract_month=1,
            expiry_year_offset=-1,
        )
        assert expl.delivery_year == 2027
        assert expl.expiry_year == 2026

        # Point-in-time historical lookup of Z7 never leaks between 1995 and 2025 references
        r1 = parse_prompt_code(
            "Z7",
            reference_date=date(1995, 1, 1),
            policy=YearResolutionPolicy.NEAREST_YEAR,
        )
        r2 = parse_prompt_code(
            "Z7",
            reference_date=date(2025, 1, 1),
            policy=YearResolutionPolicy.NEAREST_YEAR,
        )
        assert r1 == YearMonth(1997, 12)
        assert r2 == YearMonth(2027, 12)
        clear_prompt_parse_cache()
        assert validate_year_code(2027) == "2027"
        assert decode_year("2027") == 2027
        assert explain_year_resolution(2027) == YearResolutionExplanation(
            original_input="2027",
            digits_length=4,
            resolved_year=2027,
            candidates=(2027,),
            policy=YearResolutionPolicy.NEAREST_YEAR,
            reference_date=None,
            delivery_year=2027,
            expiry_year=2027,
            reason="explicit_four_digit_year",
        )
        assert encode_year(2027, digits=2) == "27"
        assert encode_year(2027, digits=1) == "7"
        with pytest.raises(InvalidYearCodeError):
            validate_year_code("0000")


class TestParsingFormattingAndNotationProfiles:
    def test_diverse_notation_parsing_and_formatting_roundtrips(self):
        ref = date(2025, 6, 1)
        assert parse_prompt_code("Z2027") == YearMonth(2027, 12)
        assert parse_prompt_code("F27", reference_date=ref) == YearMonth(2027, 1)
        assert parse_prompt_code("Jan27", reference_date=ref) == YearMonth(2027, 1)
        assert parse_prompt_code("2027-01") == YearMonth(2027, 1)
        assert parse_prompt_code("202701") == YearMonth(2027, 1)
        assert parse_prompt_code(
            "2701", profile=CHINA_MONTHLY, reference_date=ref
        ) == YearMonth(2027, 1)

        assert parse_prompt_code("Q1-27", reference_date=ref) == YearQuarter(2027, 1)
        assert parse_prompt_code("2027-Q2") == YearQuarter(2027, 2)
        assert parse_prompt_code("1Q27", reference_date=ref) == YearQuarter(2027, 1)
        assert parse_prompt_code("H1-27", reference_date=ref) == YearHalf(2027, 1)
        assert parse_prompt_code("2027-H2") == YearHalf(2027, 2)

        assert parse_prompt_code("Sum27", reference_date=ref) == Season(2027, "SUMMER")
        assert parse_prompt_code("Winter 27/28", reference_date=ref) == Season(
            2027, "WINTER"
        )
        assert parse_prompt_code("GY2027/28") == GasYear(2027)
        assert parse_prompt_code("Cal27", reference_date=ref) == CalendarYear(2027)
        assert parse_prompt_code("Cal 2027-2029") == MultiYear(2027, 2029)
        assert parse_prompt_code("2027-W05") == ISOWeek(2027, 5)
        assert parse_prompt_code("2027-03-15") == DailyTenor(date(2027, 3, 15))
        assert parse_prompt_code("15Mar27", reference_date=ref) == DailyTenor(
            date(2027, 3, 15)
        )
        assert parse_prompt_code("2027-03-15 H14") == IntradayTenor.hour_block(
            date(2027, 3, 15), 14
        )
        assert parse_prompt_code("Vintage 2026") == VintageYear(2026)
        assert parse_prompt_code("2027-01-01/2027-04-01") == CustomTenor(
            date(2027, 1, 1), date(2027, 4, 1), label="2027-01-01/2027-04-01"
        )

        strip = parse_prompt_code("Jan27-Mar27", reference_date=ref)
        assert isinstance(strip, ContractStrip)
        assert strip.component_tenors == (
            YearMonth(2027, 1),
            YearMonth(2027, 2),
            YearMonth(2027, 3),
        )
        assert format_prompt_code(strip) == "F27-H27"
        assert format_prompt_code(YearMonth(2027, 12), style="iso") == "2027-12"
        assert format_prompt_code(YearMonth(2027, 12), profile=CHINA_MONTHLY) == "2712"
        assert normalise_prompt_code(" f27 ", reference_date=ref) == "F27"

    def test_ambiguous_tokens_detected_and_explained(self):
        ref = date(2025, 6, 1)
        # M1 can be RelativeTenor(offset=1) or FuturesMonthCode M (June) 2021 (nearest) / 2031 (future)
        cands_m1 = get_prompt_candidates("M1", reference_date=ref)
        assert any(isinstance(c, RelativeTenor) for c in cands_m1)
        assert any(c == YearMonth(2021, 6) for c in cands_m1)
        cands_m1_fut = get_prompt_candidates(
            "M1", reference_date=ref, policy=YearResolutionPolicy.FUTURE_ONLY
        )
        assert any(c == YearMonth(2031, 6) for c in cands_m1_fut)
        with pytest.raises(AmbiguousPromptCodeError):
            parse_prompt_code("M1", reference_date=ref, strict_ambiguity=True)

        # H1 without year can be RelativeTenor(half 1) or FuturesMonthCode H (Mar) year 2031
        cands_h1 = get_prompt_candidates("H1", reference_date=ref)
        assert len(cands_h1) >= 2
        expl = explain_prompt_resolution("M1", reference_date=ref)
        assert expl.is_ambiguous is True
        assert validate_prompt_code(
            "F27", context=YearResolutionContext(reference_date=ref)
        )

        # Under ENERGY_EUROPE, Q+1 parses cleanly as RelativeTenor; under STRICT STANDARD_FUTURES, single-digit fails
        rel_q = parse_prompt_code("Q+1", profile=ENERGY_EUROPE)
        assert isinstance(rel_q, RelativeTenor)
        resolved_q = resolve_prompt_code(rel_q, reference_date=date(2027, 2, 1))
        assert resolved_q == YearQuarter(2027, 2)

        assert get_notation_profile("ISO_TEMPORAL") == ISO_TEMPORAL
        assert UNIVERSAL_PROFILE.profile_id == "UNIVERSAL"
        assert AGRICULTURAL_CYCLES.profile_id == "AGRICULTURAL_CYCLES"
        with pytest.raises(UnsupportedNotationError):
            parse_prompt_code("Sum27", profile=STANDARD_FUTURES, reference_date=ref)
        with pytest.raises(UnsupportedNotationError):
            parse_prompt_code("F27", profile=ISO_TEMPORAL, reference_date=ref)
        with pytest.raises(InvalidPromptCodeError):
            validate_prompt_code("NOT_A_TENOR_TOKEN")
        with pytest.raises(InvalidPromptCodeError):
            parse_prompt_code("2027-02-30")

    def test_lme_prompt_resolution_via_resolve_prompt_code(self):
        ctx = PromptResolutionContext(
            reference_date=date(2027, 3, 16),
            product_id="CAD",
            notation_profile=LME_PROMPTS,
        )
        cash = resolve_prompt_code("Cash", context=ctx)
        p3m = resolve_prompt_code("3M", context=ctx)
        assert isinstance(cash, PromptDateTenor)
        assert cash.prompt_type == LMEPromptType.CASH
        assert cash.is_rolling is True
        assert cash.prompt_date == date(2027, 3, 18)
        assert isinstance(p3m, PromptDateTenor)
        assert p3m.prompt_type == LMEPromptType.ROLLING_3M
        assert p3m.is_rolling is True
        assert p3m.prompt_date == date(2027, 6, 16)
        assert AnchorType.PROMPT_DATE in AnchorType
        with pytest.raises(
            (AmbiguousContractYearError, MissingResolutionContextError, PromptCodeError)
        ):
            parse_prompt_code("F27", profile=STANDARD_FUTURES)
