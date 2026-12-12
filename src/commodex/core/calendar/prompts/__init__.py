"""Subpackage implementing prompt encoding, parsing, formatting, profiles, and year resolution."""

from __future__ import annotations

from importlib import import_module

_EXPORTS: dict[str, str] = {
    # enums
    "AnchorType": ".enums",
    "FuturesMonthCode": ".enums",
    "LMEPromptType": ".enums",
    "TenorClassification": ".enums",
    "YearLabelPolicy": ".enums",
    "YearResolutionPolicy": ".enums",
    # month_codes
    "FUTURES_CODE_TO_MONTH": ".month_codes",
    "FUTURES_MONTH_CODES": ".month_codes",
    "FUTURES_MONTH_TO_CODE": ".month_codes",
    "compare_month_codes": ".month_codes",
    "decode_month": ".month_codes",
    "encode_month": ".month_codes",
    "generate_month_codes": ".month_codes",
    "is_valid_month_code": ".month_codes",
    "month_code_to_name": ".month_codes",
    "month_code_to_number": ".month_codes",
    "month_codes_between": ".month_codes",
    "month_name_to_code": ".month_codes",
    "month_number_to_code": ".month_codes",
    "next_month_code": ".month_codes",
    "normalise_month_code": ".month_codes",
    "offset_month_code": ".month_codes",
    "previous_month_code": ".month_codes",
    "validate_month_code": ".month_codes",
    # year_codes
    "YearResolutionContext": ".year_codes",
    "YearResolutionExplanation": ".year_codes",
    "decode_year": ".year_codes",
    "encode_year": ".year_codes",
    "explain_year_resolution": ".year_codes",
    "get_candidate_years": ".year_codes",
    "resolve_contract_year": ".year_codes",
    "resolve_four_digit_year": ".year_codes",
    "resolve_single_digit_year": ".year_codes",
    "resolve_two_digit_year": ".year_codes",
    "validate_year_code": ".year_codes",
    "validate_year_resolution_context": ".year_codes",
    # profiles
    "AGRICULTURAL_CYCLES": ".profiles",
    "CHINA_MONTHLY": ".profiles",
    "DEFAULT_PROFILES": ".profiles",
    "ENERGY_EUROPE": ".profiles",
    "ENERGY_NORTH_AMERICA": ".profiles",
    "ENVIRONMENTAL_VINTAGES": ".profiles",
    "ISO_TEMPORAL": ".profiles",
    "LME_PROMPTS": ".profiles",
    "PromptNotationProfile": ".profiles",
    "STANDARD_FUTURES": ".profiles",
    "UNIVERSAL_PROFILE": ".profiles",
    "get_notation_profile": ".profiles",
    # parsing
    "PromptParseResult": ".parsing",
    "clear_prompt_parse_cache": ".parsing",
    "explain_prompt_resolution": ".parsing",
    "get_prompt_candidates": ".parsing",
    "parse_annual_tenor": ".parsing",
    "parse_contract_strip": ".parsing",
    "parse_daily_tenor": ".parsing",
    "parse_irregular_prompt": ".parsing",
    "parse_month_code": ".parsing",
    "parse_monthly_tenor": ".parsing",
    "parse_prompt_code": ".parsing",
    "parse_quarterly_tenor": ".parsing",
    "parse_relative_tenor": ".parsing",
    "parse_seasonal_tenor": ".parsing",
    "parse_weekly_tenor": ".parsing",
    "parse_year_code": ".parsing",
    # formatting
    "format_prompt_code": ".formatting",
    "normalise_prompt_code": ".formatting",
    # resolution
    "PromptResolutionContext": ".resolution",
    "resolve_prompt_code": ".resolution",
    # validation
    "validate_prompt_code": ".validation",
}

__all__ = tuple(sorted(_EXPORTS))


def __getattr__(name: str):
    if name in _EXPORTS:
        value = getattr(import_module(_EXPORTS[name], __name__), name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__():
    return sorted(set(globals()) | set(__all__))
