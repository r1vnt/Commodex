"""Lagged averages: the 6-1-3 notation of oil-linked prices.

``window-lag-hold`` means: average the reference over ``window`` whole
months, ending ``lag`` whole months before the price applies, and keep that
price for ``hold`` months. Under 6-1-3 the price for January to March is the
average of June to November: December is the one-month lag.

Hold blocks are aligned to calendar months from ``anchor_month`` (January
by default), so 6-1-3 blocks are the calendar quarters and every period in a
block shares one averaging window. A period that crosses a block boundary
has no single lagged price and is refused.

Without a window, a lag simply shifts the period back: a February period
with a one-month lag prices on January. That is the plain lag of a floating
leg, not the window-lag-hold form.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from ..exceptions import InvalidSwapPriceRuleError

__all__ = ["LaggedAverage", "add_months", "hold_block", "lagged_window"]

_NOTATION = re.compile(r"^\s*(\d+)\s*-\s*(\d+)\s*-\s*(\d+)\s*$")


def add_months(day: date, months: int) -> date:
    """``day`` moved by whole months, clamped to the end of a shorter month."""
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    month += 1
    following = date(year + (month == 12), month % 12 + 1, 1)
    return date(year, month, min(day.day, (following - timedelta(days=1)).day))


def _month_start(day: date) -> date:
    return day.replace(day=1)


def hold_block(day: date, hold_months: int, anchor_month: int = 1) -> tuple[date, date]:
    """The first and last day of the ``hold_months`` block, aligned to ``anchor_month``, that holds ``day``."""
    index = day.year * 12 + day.month - 1 - (anchor_month - 1)
    first = (index // hold_months) * hold_months + anchor_month - 1
    start = date(first // 12, first % 12 + 1, 1)
    return start, add_months(start, hold_months) - timedelta(days=1)


def _check(name: str, value, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise InvalidSwapPriceRuleError(f"{name} must be an int >= {minimum}")
    return value


def lagged_window(accrual_start: date, accrual_end: date, lag_months: int = 0, window_months: int | None = None,
                  hold_months: int | None = None, anchor_month: int = 1) -> tuple[date, date]:
    """The fixing window that prices a period.

    * no lag and no window: the period itself;
    * a lag without a window: the period shifted back ``lag_months``;
    * a window: ``window_months`` whole months ending ``lag_months`` before the
      start of the period's month, or of its hold block when ``hold_months`` is
      stated.
    """
    _check("lag_months", lag_months, 0)
    if window_months is None:
        if hold_months is not None:
            raise InvalidSwapPriceRuleError("A hold period applies to a lagged average; state window_months")
        if not lag_months:
            return accrual_start, accrual_end
        start = add_months(accrual_start, -lag_months)
        end = add_months(accrual_end + timedelta(days=1), -lag_months) - timedelta(days=1)
        return start, end
    _check("window_months", window_months, 1)
    if hold_months is None:
        begins = _month_start(accrual_start)
    else:
        _check("hold_months", hold_months, 1)
        if not 1 <= anchor_month <= 12:
            raise InvalidSwapPriceRuleError("anchor_month is a month number, 1 to 12")
        begins, block_end = hold_block(accrual_start, hold_months, anchor_month)
        if accrual_end > block_end:
            raise InvalidSwapPriceRuleError(
                f"The period {accrual_start} to {accrual_end} crosses the {hold_months}-month hold block ending "
                f"{block_end}; it has no single lagged price")
    end_exclusive = add_months(begins, -lag_months)
    return add_months(end_exclusive, -window_months), end_exclusive - timedelta(days=1)


@dataclass(frozen=True, slots=True)
class LaggedAverage:
    """A ``window-lag-hold`` lagged average, such as 6-1-3."""

    window_months: int
    lag_months: int
    hold_months: int
    anchor_month: int = 1

    def __post_init__(self):
        _check("window_months", self.window_months, 1)
        _check("lag_months", self.lag_months, 0)
        _check("hold_months", self.hold_months, 1)
        if not 1 <= self.anchor_month <= 12:
            raise InvalidSwapPriceRuleError("anchor_month is a month number, 1 to 12")

    @classmethod
    def parse(cls, notation: str, *, anchor_month: int = 1) -> LaggedAverage:
        """Read ``"6-1-3"`` as six-month average, one-month lag, three-month hold."""
        match = _NOTATION.match(notation) if isinstance(notation, str) else None
        if match is None:
            raise InvalidSwapPriceRuleError(f"{notation!r} is not window-lag-hold notation, such as '6-1-3'")
        window, lag, hold = (int(g) for g in match.groups())
        return cls(window_months=window, lag_months=lag, hold_months=hold, anchor_month=anchor_month)

    @property
    def notation(self) -> str:
        return f"{self.window_months}-{self.lag_months}-{self.hold_months}"

    def window(self, accrual_start: date, accrual_end: date) -> tuple[date, date]:
        """The averaging window of the period ``[accrual_start, accrual_end]``."""
        return lagged_window(accrual_start, accrual_end, self.lag_months, self.window_months, self.hold_months,
                             self.anchor_month)

    def block(self, day: date) -> tuple[date, date]:
        """The hold block that contains ``day``."""
        return hold_block(day, self.hold_months, self.anchor_month)

    def rule_terms(self) -> dict[str, int]:
        """Keyword arguments for a floating rule or formula component using this lagged average."""
        return {"lag_months": self.lag_months, "window_months": self.window_months,
                "hold_months": self.hold_months, "hold_anchor_month": self.anchor_month}
