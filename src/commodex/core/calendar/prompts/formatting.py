"""Canonical formatting and normalisation for commodity tenors and prompt codes."""

from __future__ import annotations

from datetime import date
from typing import Any

from ..constants import MONTH_ABBREVIATIONS
from ..exceptions import InvalidPromptCodeError
from ..tenors import (
    BimonthlyTenor,
    CalendarYear,
    ComplianceYear,
    ContractStrip,
    CropYear,
    CustomTenor,
    DailyTenor,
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
    VintageYear,
    WaterYear,
    WeekendTenor,
    YearHalf,
)
from ..types import DateRange, YearMonth, YearQuarter, YearSeason
from .profiles import PromptNotationProfile, get_notation_profile


def format_prompt_code(
    tenor: Any,
    *,
    profile: str | PromptNotationProfile | None = None,
    style: str | None = None,
    year_digits: int = 2,
) -> str:
    """Format a canonical tenor into a standardised or profile-specific prompt string."""
    prof = get_notation_profile(profile)
    fmt = (style or "").lower()

    if isinstance(tenor, YearMonth):
        if fmt == "iso" or prof.profile_id == "ISO_TEMPORAL":
            return f"{tenor.year:04d}-{tenor.month:02d}"
        if fmt in {"numeric", "yyyymm"}:
            return f"{tenor.year:04d}{tenor.month:02d}"
        if fmt == "yymm" or prof.profile_id == "CHINA_MONTHLY":
            return f"{tenor.year % 100:02d}{tenor.month:02d}"
        if fmt == "month_name":
            return f"{MONTH_ABBREVIATIONS[tenor.month]}{tenor.year % 100:02d}"
        digits = (
            4
            if (4 in prof.allowed_year_lengths and year_digits == 4)
            else (2 if 2 in prof.allowed_year_lengths else 1)
        )
        return tenor.code(year_digits=digits)

    if isinstance(tenor, YearQuarter):
        if fmt == "iso" or prof.profile_id == "ISO_TEMPORAL":
            return f"{tenor.year:04d}-Q{tenor.quarter}"
        if fmt == "year_first":
            return f"{tenor.year:04d}Q{tenor.quarter}"
        suf = f"{tenor.year:04d}" if year_digits == 4 else f"{tenor.year % 100:02d}"
        return f"Q{tenor.quarter}-{suf}"

    if isinstance(tenor, YearHalf):
        suf = f"{tenor.year:04d}" if year_digits == 4 else f"{tenor.year % 100:02d}"
        return f"H{tenor.half}-{suf}"

    if isinstance(tenor, CalendarYear):
        if fmt == "iso" or prof.profile_id == "ISO_TEMPORAL":
            return f"{tenor.year:04d}"
        suf = f"{tenor.year:04d}" if year_digits == 4 else f"{tenor.year % 100:02d}"
        return f"CAL{suf}"

    if isinstance(tenor, MultiYear):
        return f"CAL{tenor.start_year:04d}-{tenor.end_year:04d}"

    if isinstance(tenor, ISOWeek):
        if fmt == "compact":
            suf = f"{tenor.year % 100:02d}" if year_digits == 2 else f"{tenor.year:04d}"
            return f"W{tenor.week:02d}-{suf}"
        return f"{tenor.year:04d}-W{tenor.week:02d}"

    if isinstance(tenor, Season):
        prefix = (
            "SUM"
            if "SUMMER" in tenor.season
            else "WIN"
            if "WINTER" in tenor.season
            else tenor.season[:3].upper()
        )
        suf = f"{tenor.year:04d}" if year_digits == 4 else f"{tenor.year % 100:02d}"
        return f"{prefix}{suf}"

    if isinstance(tenor, YearSeason):
        prefix = (
            "SUM"
            if "SUMMER" in tenor.season.upper()
            else "WIN"
            if "WINTER" in tenor.season.upper()
            else tenor.season[:3].upper()
        )
        suf = f"{tenor.year:04d}" if year_digits == 4 else f"{tenor.year % 100:02d}"
        return f"{prefix}{suf}"

    if isinstance(tenor, GasYear):
        if fmt == "short":
            return f"GY{tenor.year % 100:02d}"
        return f"GY{tenor.year:04d}/{(tenor.year + 1) % 100:02d}"

    if isinstance(
        tenor, (CropYear, MarketingYear, FinancialYear, ComplianceYear, WaterYear)
    ):
        prefix = {
            CropYear: "CROP",
            MarketingYear: "MY",
            FinancialYear: "FY",
            ComplianceYear: "CY",
            WaterYear: "WY",
        }[type(tenor)]
        return f"{prefix}{tenor.year:04d}"

    if isinstance(tenor, VintageYear):
        return f"Vintage{tenor.year:04d}"

    if isinstance(tenor, DailyTenor):
        if fmt == "named":
            return f"{tenor.value.day:02d}{MONTH_ABBREVIATIONS[tenor.value.month]}{tenor.value.year % 100:02d}"
        return tenor.value.isoformat()

    if type(tenor) is date:
        return tenor.isoformat()

    if isinstance(tenor, PromptDateTenor):
        return (
            tenor.rolling_code
            if (tenor.is_rolling and tenor.rolling_code)
            else tenor.prompt_date.isoformat()
        )

    if isinstance(tenor, WeekendTenor):
        return f"WE {tenor.start_date.isoformat()}"

    if isinstance(tenor, FortnightlyTenor):
        return (
            f"{tenor.start_date.isoformat()}/{(tenor.to_date_range().end).isoformat()}"
        )

    if isinstance(tenor, CustomTenor):
        return f"{tenor.start.isoformat()}/{tenor.end.isoformat()}"

    if isinstance(tenor, DateRange):
        return f"{tenor.start.isoformat()}/{tenor.end.isoformat()}"

    if isinstance(tenor, IntradayTenor):
        if tenor.block_index is not None:
            local_d = tenor.to_date_range().start
            return f"{local_d.isoformat()} H{tenor.block_index}"
        return f"{tenor.start.isoformat()}/{tenor.end.isoformat()}"

    if isinstance(tenor, RelativeTenor):
        if tenor.symbol:
            return tenor.symbol
        return f"REL:{tenor.tenor_type.value}:{tenor.offset:+d}"

    if isinstance(tenor, ContractStrip):
        return (
            f"{format_prompt_code(tenor.component_tenors[0], profile=prof, year_digits=year_digits)}"
            f"-{format_prompt_code(tenor.component_tenors[-1], profile=prof, year_digits=year_digits)}"
        )

    if isinstance(tenor, (BimonthlyTenor, FourMonthlyTenor)):
        ms = tenor.months
        return f"{format_prompt_code(ms[0], year_digits=year_digits)}-{format_prompt_code(ms[-1], year_digits=year_digits)}"

    if isinstance(tenor, EventLinkedTenor):
        return tenor.event_id

    raise InvalidPromptCodeError(
        f"Cannot format object of type {type(tenor).__name__} as a prompt code."
    )


def normalise_prompt_code(
    text: str,
    *,
    profile: str | PromptNotationProfile | None = None,
    context: Any = None,
    reference_date: date | None = None,
    style: str | None = None,
    year_digits: int = 2,
) -> str:
    """Parse ``text`` and re-emit its canonical formatted representation."""
    from .parsing import parse_prompt_code

    tenor = parse_prompt_code(
        text, profile=profile, context=context, reference_date=reference_date
    )
    return format_prompt_code(
        tenor, profile=profile, style=style, year_digits=year_digits
    )


__all__ = (
    "format_prompt_code",
    "normalise_prompt_code",
)
