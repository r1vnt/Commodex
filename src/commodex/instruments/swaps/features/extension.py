"""Extension: an accepted ``extend`` election moves the swap's termination date.

The new termination date is the feature's ``extended_termination`` (a date),
or ``extension_months`` whole months after the current termination date
(clamped to month end when the original ends on a month end). Every leg
then generates periods to the new date on its own schedule; periods before
the old termination date are unchanged because the schedule is anchored to
the effective date. A ``decline``, or no election by the deadline, leaves the
swap as it is.

Per-period terms follow the new periods (:func:`move_termination`): a leg
with a price per period or a volume per period gets an entry for each added
period, at the feature's ``extension_price`` or ``extension_quantity`` when
stated and otherwise at its last period's value ("on the same terms"), and
loses its entries for periods that no longer exist. Every default used is
reported, so the assumption is on the record.
"""

from __future__ import annotations

import calendar as _calendar
from dataclasses import replace
from datetime import date
from decimal import Decimal

from ..enums import FeatureKind
from ..exceptions import InvalidSwapFeatureError
from .elections import _day

__all__ = ["extended_termination", "move_termination"]


def _add_months(day: date, months: int) -> date:
    month_index = day.month - 1 + months
    year, month = day.year + month_index // 12, month_index % 12 + 1
    last = _calendar.monthrange(year, month)[1]
    at_month_end = day.day == _calendar.monthrange(day.year, day.month)[1]
    return date(year, month, last if at_month_end else min(day.day, last))


def extended_termination(feature, current_termination: date) -> date:
    """The termination date after an extension under ``feature``."""
    if feature.kind is not FeatureKind.EXTENDIBLE:
        raise InvalidSwapFeatureError(f"{feature.feature_id} is a {feature.kind.value} feature, not an extension")
    stated, months = _day(feature.terms.get("extended_termination")), feature.terms.get("extension_months")
    if stated is not None and months is not None:
        raise InvalidSwapFeatureError(f"{feature.feature_id}: state extended_termination or extension_months, "
                                      "not both")
    if stated is not None:
        new = stated if type(stated) is date else stated.date()
    elif months is not None:
        try:
            count = int(str(months))
        except ValueError as exc:
            raise InvalidSwapFeatureError(f"{feature.feature_id}: extension_months is a whole number") from exc
        if count <= 0:
            raise InvalidSwapFeatureError(f"{feature.feature_id}: extension_months is at least 1")
        new = _add_months(current_termination, count)
    else:
        raise InvalidSwapFeatureError(f"{feature.feature_id}: an extension states extended_termination or "
                                      "extension_months, so its new termination date is known")
    if new <= current_termination:
        raise InvalidSwapFeatureError(f"{feature.feature_id}: the extended termination {new} is not after the "
                                      f"current termination {current_termination}")
    return new


def move_termination(instrument, termination: date, *, extension_price=None,
                     extension_quantity=None) -> tuple[object, tuple[str, ...]]:
    """``instrument`` ending on ``termination``, with its per-period schedules fitted to the new periods.

    Returns the new instrument and a note for every value assumed for an
    added period. Stepped and escalating prices and constant or rate-based
    volumes extend by themselves and are left alone.
    """
    from ..legs.fixed import FixedScheduleKind, PeriodPrice
    from ..quantities.schedules import period_starts

    notes: list[str] = []
    legs = []
    for leg in instrument.legs:
        starts = period_starts(leg.schedule, instrument.effective_date, termination)
        rule, quantity = leg.price_rule, leg.quantity_rule
        prices = rule.fixed_schedule
        if prices is not None and prices.kind is FixedScheduleKind.PER_PERIOD:
            known = {p.period_start: p for p in prices.period_prices}
            last = max(prices.period_prices, key=lambda p: p.period_start)
            added = [d for d in starts if d not in known]
            price = Decimal(str(extension_price)) if extension_price is not None else last.price
            if added and extension_price is None:
                notes.append(f"leg {leg.leg_id}: added periods priced at its last fixed price {last.price}")
            entries = tuple(known.get(d) or PeriodPrice(period_start=d, price=price) for d in starts)
            rule = replace(rule, fixed_schedule=replace(prices, period_prices=entries))
        if quantity.schedule:
            known = {v.period_start: v for v in quantity.schedule}
            last = max(quantity.schedule, key=lambda v: v.period_start)
            added = [d for d in starts if d not in known]
            if added and extension_quantity is None:
                notes.append(f"leg {leg.leg_id}: added periods take its last scheduled volume")

            def extra(day, last=last):
                entry = replace(last, period_start=day)
                if extension_quantity is None:
                    return entry
                value = Decimal(str(extension_quantity))
                return replace(entry, rate=value) if last.rate is not None else replace(entry, quantity=value)

            quantity = replace(quantity, schedule=tuple(known.get(d) or extra(d) for d in starts))
        legs.append(leg if rule is leg.price_rule and quantity is leg.quantity_rule
                    else replace(leg, price_rule=rule, quantity_rule=quantity))
    return replace(instrument, legs=tuple(legs), termination_date=termination), tuple(notes)
