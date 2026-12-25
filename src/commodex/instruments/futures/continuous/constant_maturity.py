"""Constant-maturity weights: blend the two contracts that bracket a target maturity.

Time to maturity is counted in calendar days from the valuation day to each
contract's last trading day (its expiry, when that is the only date). The
weights come from Calendar's
:func:`~commodex.core.calendar.rolling.strategies.constant_maturity.calculate_constant_maturity_weights`,
so the weighted-average maturity equals the target exactly.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from itertools import pairwise

from ....core.calendar.business_days import business_days_between
from ....core.calendar.rolling.strategies.constant_maturity import (
    calculate_constant_maturity_weights,
)
from ..base import FuturesInstrument
from ..classification import listing_status
from ..enums import ListingStatus
from ..exceptions import FuturesValidationError
from ..expiry.dates import ContractDate, contract_dates
from .definition import ContinuousSeriesDefinition, MaturityBasis
from .selection import Holding, Selection

__all__ = ["cm_selection", "days_to_maturity"]


def days_to_maturity(instrument: FuturesInstrument, day: date, *, anchor: ContractDate | str = "last_trade",
                     basis: MaturityBasis | str = MaturityBasis.CALENDAR_DAYS, calendar=None) -> int:
    """Days from ``day`` to the contract's ``anchor`` date, counted on ``basis``.

    The last-trade anchor falls back to expiry when a contract has no last
    trading day; other anchors must be present.
    """
    dates = contract_dates(instrument)
    anchor = ContractDate(anchor)
    target = dates.get(anchor)
    if target is None and anchor is ContractDate.LAST_TRADE:
        target = dates.expiry
    if target is None:
        raise FuturesValidationError(f"{instrument.instrument_id} has no {anchor.value} date")
    if MaturityBasis(basis) is MaturityBasis.CALENDAR_DAYS:
        return (target - day).days
    if target >= day:  # business days after ``day``, up to and including the anchor date
        return business_days_between(day, target, calendar, include_start=False, include_end=True)
    return -business_days_between(target, day, calendar, include_start=False, include_end=True)


def cm_selection(definition: ContinuousSeriesDefinition, contracts: Sequence[FuturesInstrument],
                 day: date, *, calendar=None) -> Selection:
    """The two bracketing contracts and their weights on ``day``."""
    target = definition.target_maturity_days
    candidates = sorted(((days_to_maturity(c, day, anchor=definition.maturity_anchor,
                                           basis=definition.maturity_basis, calendar=calendar), c) for c in contracts
                         if listing_status(c.lifecycle, day) is ListingStatus.TRADING),
                        key=lambda mc: (mc[0], str(mc[1].instrument_id)))
    candidates = [(m, c) for m, c in candidates if m >= 0]
    for (near_m, near), (far_m, far) in pairwise(candidates):
        if near_m <= target <= far_m and far_m > near_m:
            w_near, w_far = calculate_constant_maturity_weights(Decimal(near_m), Decimal(far_m), target,
                                                                precision=definition.precision)
            holdings = tuple(h for h in (Holding(instrument=near, weight=w_near), Holding(instrument=far,
                                                                                          weight=w_far))
                             if h.weight != 0)
            return Selection(day=day, holdings=holdings,
                             reason=f"{target} days between {near_m} and {far_m} days to maturity")
    span = f"{candidates[0][0]} to {candidates[-1][0]}" if candidates else "no trading contracts"
    raise FuturesValidationError(f"Target maturity {target} days is not bracketed on {day} ({span})")
