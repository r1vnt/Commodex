"""Enumerations for prompt codes, year resolution, tenors, and irregular prompts."""

from __future__ import annotations

from ..enums import CalendarEnum


class FuturesMonthCode(CalendarEnum):
    """Standard twelve-month futures delivery codes (F..Z)."""

    JANUARY = "F"
    FEBRUARY = "G"
    MARCH = "H"
    APRIL = "J"
    MAY = "K"
    JUNE = "M"
    JULY = "N"
    AUGUST = "Q"
    SEPTEMBER = "U"
    OCTOBER = "V"
    NOVEMBER = "X"
    DECEMBER = "Z"

    @property
    def month_number(self) -> int:
        return _CODE_TO_MONTH[self.value]

    @property
    def full_name(self) -> str:
        return _CODE_TO_FULL_NAME[self.value]

    @property
    def short_name(self) -> str:
        return _CODE_TO_SHORT_NAME[self.value]

    @classmethod
    def from_month(cls, month: int) -> FuturesMonthCode:
        if type(month) is not int or not 1 <= month <= 12:
            from ..exceptions import InvalidMonthCodeError

            raise InvalidMonthCodeError(
                f"Month number must lie in 1..12, got {month!r}."
            )
        return _MONTH_TO_MEMBER[month]

    @classmethod
    def from_code(cls, code: str) -> FuturesMonthCode:
        if not isinstance(code, str) or not code.strip():
            from ..exceptions import InvalidMonthCodeError

            raise InvalidMonthCodeError("Month code must be a non-empty string.")
        cleaned = code.strip().upper()
        if cleaned not in _CODE_TO_MEMBER:
            from ..exceptions import InvalidMonthCodeError

            raise InvalidMonthCodeError(
                f"Unknown futures month code {code!r}; expected one of {tuple(_CODE_TO_MEMBER)}."
            )
        return _CODE_TO_MEMBER[cleaned]


_ORDERED_MONTHS: tuple[tuple[int, FuturesMonthCode, str, str], ...] = (
    (1, FuturesMonthCode.JANUARY, "January", "JAN"),
    (2, FuturesMonthCode.FEBRUARY, "February", "FEB"),
    (3, FuturesMonthCode.MARCH, "March", "MAR"),
    (4, FuturesMonthCode.APRIL, "April", "APR"),
    (5, FuturesMonthCode.MAY, "May", "MAY"),
    (6, FuturesMonthCode.JUNE, "June", "JUN"),
    (7, FuturesMonthCode.JULY, "July", "JUL"),
    (8, FuturesMonthCode.AUGUST, "August", "AUG"),
    (9, FuturesMonthCode.SEPTEMBER, "September", "SEP"),
    (10, FuturesMonthCode.OCTOBER, "October", "OCT"),
    (11, FuturesMonthCode.NOVEMBER, "November", "NOV"),
    (12, FuturesMonthCode.DECEMBER, "December", "DEC"),
)

_MONTH_TO_MEMBER: dict[int, FuturesMonthCode] = {
    m: member for m, member, _, _ in _ORDERED_MONTHS
}
_CODE_TO_MEMBER: dict[str, FuturesMonthCode] = {
    member.value: member for _, member, _, _ in _ORDERED_MONTHS
}
_CODE_TO_MONTH: dict[str, int] = {
    member.value: m for m, member, _, _ in _ORDERED_MONTHS
}
_CODE_TO_FULL_NAME: dict[str, str] = {
    member.value: full for _, member, full, _ in _ORDERED_MONTHS
}
_CODE_TO_SHORT_NAME: dict[str, str] = {
    member.value: short for _, member, _, short in _ORDERED_MONTHS
}


class YearResolutionPolicy(CalendarEnum):
    """Policy governing disambiguation of 1- and 2-digit contract year codes."""

    STRICT = "strict"
    EXPLICIT_DECADE = "explicit_decade"
    EXPLICIT_CENTURY = "explicit_century"
    NEAREST_YEAR = "nearest_year"
    FUTURE_ONLY = "future_only"
    HISTORICAL_ONLY = "historical_only"
    ROLLING_WINDOW = "rolling_window"
    LISTED_CONTRACT_ONLY = "listed_contract_only"
    RETURN_CANDIDATES = "return_candidates"


class AnchorType(CalendarEnum):
    """Explicit temporal or contractual anchor for resolving relative tenors."""

    CALENDAR_DATE = "calendar_date"
    CALENDAR_MONTH = "calendar_month"
    BUSINESS_DATE = "business_date"
    TRADE_DATE = "trade_date"
    DELIVERY_DATE = "delivery_date"
    ELIGIBLE_CONTRACT = "eligible_contract"
    LISTED_CONTRACT = "listed_contract"
    ACTIVE_CONTRACT = "active_contract"
    PROMPT_DATE = "prompt_date"
    VALUATION_TIMESTAMP = "valuation_timestamp"


class YearLabelPolicy(CalendarEnum):
    """Rule mapping a cross-year season/operational year to its nominal label year."""

    START_YEAR = "start_year"
    END_YEAR = "end_year"
    SPAN = "span"
    CONTAINING_MAJORITY = "containing_majority"


class TenorClassification(CalendarEnum):
    """Comprehensive granularity classification across physical and derivative commodity tenors."""

    INTRADAY = "intraday"
    HOURLY = "hourly"
    HALF_HOURLY = "half_hourly"
    QUARTER_HOURLY = "quarter_hourly"
    DAILY = "daily"
    WEEKEND = "weekend"
    WEEKLY = "weekly"
    FORTNIGHTLY = "fortnightly"
    MONTHLY = "monthly"
    BIMONTHLY = "bimonthly"
    QUARTERLY = "quarterly"
    FOUR_MONTHLY = "four_monthly"
    HALF_YEARLY = "half_yearly"
    SEASONAL = "seasonal"
    CALENDAR_YEAR = "calendar_year"
    GAS_YEAR = "gas_year"
    CROP_YEAR = "crop_year"
    MARKETING_YEAR = "marketing_year"
    FINANCIAL_YEAR = "financial_year"
    COMPLIANCE_YEAR = "compliance_year"
    VINTAGE = "vintage"
    MULTI_YEAR = "multi_year"
    IRREGULAR_PROMPT = "irregular_prompt"
    CUSTOM_PERIOD = "custom_period"
    EVENT_LINKED = "event_linked"
    CONTRACT_STRIP = "contract_strip"
    RELATIVE = "relative"

    def to_base_tenor_type(self):
        from ..enums import TenorType

        return {
            TenorClassification.INTRADAY: TenorType.IRREGULAR,
            TenorClassification.HOURLY: TenorType.DAILY,
            TenorClassification.HALF_HOURLY: TenorType.DAILY,
            TenorClassification.QUARTER_HOURLY: TenorType.DAILY,
            TenorClassification.DAILY: TenorType.DAILY,
            TenorClassification.WEEKEND: TenorType.WEEKLY,
            TenorClassification.WEEKLY: TenorType.WEEKLY,
            TenorClassification.FORTNIGHTLY: TenorType.WEEKLY,
            TenorClassification.MONTHLY: TenorType.MONTHLY,
            TenorClassification.BIMONTHLY: TenorType.MONTHLY,
            TenorClassification.QUARTERLY: TenorType.QUARTERLY,
            TenorClassification.FOUR_MONTHLY: TenorType.QUARTERLY,
            TenorClassification.HALF_YEARLY: TenorType.SEASONAL,
            TenorClassification.SEASONAL: TenorType.SEASONAL,
            TenorClassification.CALENDAR_YEAR: TenorType.ANNUAL,
            TenorClassification.GAS_YEAR: TenorType.ANNUAL,
            TenorClassification.CROP_YEAR: TenorType.ANNUAL,
            TenorClassification.MARKETING_YEAR: TenorType.ANNUAL,
            TenorClassification.FINANCIAL_YEAR: TenorType.ANNUAL,
            TenorClassification.COMPLIANCE_YEAR: TenorType.ANNUAL,
            TenorClassification.VINTAGE: TenorType.ANNUAL,
            TenorClassification.MULTI_YEAR: TenorType.ANNUAL,
            TenorClassification.IRREGULAR_PROMPT: TenorType.IRREGULAR,
            TenorClassification.CUSTOM_PERIOD: TenorType.IRREGULAR,
            TenorClassification.EVENT_LINKED: TenorType.IRREGULAR,
            TenorClassification.CONTRACT_STRIP: TenorType.IRREGULAR,
            TenorClassification.RELATIVE: TenorType.IRREGULAR,
        }[self]


class LMEPromptType(CalendarEnum):
    """LME irregular and rolling prompt classification."""

    CASH = "cash"
    TOM = "tom"
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    ROLLING_3M = "rolling_3m"
    ROLLING_MONTHS = "rolling_months"
    EXACT_DATE = "exact_date"
    QUARTERLY = "quarterly"


__all__ = (
    "AnchorType",
    "FuturesMonthCode",
    "LMEPromptType",
    "TenorClassification",
    "YearLabelPolicy",
    "YearResolutionPolicy",
)
