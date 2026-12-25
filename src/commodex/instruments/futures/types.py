"""Value types of a listed future: its maturity, and exact decimal handling.

Contract economics and price limits live in ``futures.quotation``
(``ContractEconomics`` and ``FuturesPriceLimits``).
"""

from __future__ import annotations

import calendar as _calendar
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ...core.calendar.types import YearMonth
from .enums import MaturityType
from .exceptions import FuturesValidationError, InvalidFuturesMaturityError

__all__ = ["FuturesMaturity", "exact_decimal"]

_MONTH_CODES = "FGHJKMNQUVXZ"


def exact_decimal(value, name: str, *, positive: bool = False, allow_zero: bool = True) -> Decimal:
    """``value`` as a finite Decimal; floats are refused so contractual values stay exact."""
    if isinstance(value, bool) or not isinstance(value, (int, Decimal, str)):
        raise FuturesValidationError(f"{name} must be exact (int, Decimal or str), not {type(value).__name__}")
    try:
        result = Decimal(value)
    except ArithmeticError as error:
        raise FuturesValidationError(f"{name} is not a number") from error
    if not result.is_finite():
        raise FuturesValidationError(f"{name} must be finite")
    if positive and (result < 0 or (result == 0 and not allow_zero)):
        raise FuturesValidationError(f"{name} must be positive")
    return result


def _text(value, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FuturesValidationError(f"{name} is required")
    return value.strip()


# --------------------------------------------------------------------------------------------- maturity


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesMaturity:
    """One listed maturity: its type and the period it covers.

    ``start``/``end`` are the delivery or settlement period (inclusive). A
    monthly contract covers its calendar month; a daily prompt covers one
    day. ``contract_month`` is the listing month, which for most products is
    also the period (``code`` is the exchange month code, e.g. ``H27``).
    """

    maturity_type: MaturityType
    start: date
    end: date
    contract_month: YearMonth | None = None
    label: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "maturity_type", MaturityType(self.maturity_type))
        if type(self.start) is not date or type(self.end) is not date:
            raise InvalidFuturesMaturityError("A maturity needs start and end dates")
        if self.end < self.start:
            raise InvalidFuturesMaturityError("A maturity cannot end before it starts")
        if self.contract_month is not None and not isinstance(self.contract_month, YearMonth):
            raise InvalidFuturesMaturityError("contract_month must be a YearMonth")
        kind = self.maturity_type
        if kind in (MaturityType.DAILY, MaturityType.DAILY_PROMPT) and self.start != self.end:
            raise InvalidFuturesMaturityError("A daily maturity covers one day")
        if kind is MaturityType.WEEKLY and (self.end - self.start).days > 6:
            raise InvalidFuturesMaturityError("A weekly maturity covers at most seven days")
        if kind is MaturityType.MONTHLY:
            month_start = self.start.replace(day=1)
            if self.end != _month_end(month_start) or self.start != month_start:
                raise InvalidFuturesMaturityError("A monthly maturity covers one whole calendar month")
            if self.contract_month is None:
                object.__setattr__(self, "contract_month", YearMonth(self.start.year, self.start.month))
        if self.label is not None:
            object.__setattr__(self, "label", _text(self.label, "label"))

    @classmethod
    def monthly(cls, year: int, month: int) -> FuturesMaturity:
        start = date(year, month, 1)
        return cls(maturity_type=MaturityType.MONTHLY, start=start, end=_month_end(start))

    @classmethod
    def quarterly(cls, year: int, quarter: int) -> FuturesMaturity:
        if quarter not in (1, 2, 3, 4):
            raise InvalidFuturesMaturityError("A quarter is 1 to 4")
        start = date(year, 3 * quarter - 2, 1)
        return cls(maturity_type=MaturityType.QUARTERLY, start=start, end=_month_end(date(year, 3 * quarter, 1)),
                   contract_month=YearMonth(year, start.month), label=f"Q{quarter}-{year}")

    @classmethod
    def annual(cls, year: int) -> FuturesMaturity:
        """A calendar-year maturity (1 January to 31 December)."""
        return cls(maturity_type=MaturityType.ANNUAL, start=date(year, 1, 1), end=date(year, 12, 31),
                   contract_month=YearMonth(year, 1), label=f"Cal-{year}")

    @classmethod
    def daily(cls, day: date, *, prompt: bool = False) -> FuturesMaturity:
        return cls(maturity_type=MaturityType.DAILY_PROMPT if prompt else MaturityType.DAILY, start=day, end=day)

    @property
    def code(self) -> str | None:
        """The exchange month code (``H27`` for March 2027) for month-based maturities."""
        if self.contract_month is None:
            return None
        return f"{_MONTH_CODES[self.contract_month.month - 1]}{self.contract_month.year % 100:02d}"

    @property
    def name(self) -> str:
        if self.label:
            return self.label
        if self.maturity_type is MaturityType.MONTHLY:
            return f"{self.start.year}-{self.start.month:02d}"
        if self.start == self.end:
            return self.start.isoformat()
        return f"{self.start.isoformat()}/{self.end.isoformat()}"

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    def __lt__(self, other: FuturesMaturity) -> bool:  # chronological ordering of maturities
        return (self.start, self.end) < (other.start, other.end)


def _month_end(day: date) -> date:
    return day.replace(day=_calendar.monthrange(day.year, day.month)[1])
