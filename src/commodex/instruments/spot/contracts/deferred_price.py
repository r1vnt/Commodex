"""Defer determination while retaining the contract's existing delivery rules."""

from dataclasses import replace
from datetime import date, datetime

from ..base import SpotInstrument
from ..enums import PriceType
from ..exceptions import SpotValidationError


def deferred_price(instrument: SpotInstrument, *, determination_date: date) -> SpotInstrument:
    dates = instrument.dates
    if type(determination_date) is not date or determination_date <= instrument.trade_date:
        raise SpotValidationError("Deferred determination must follow trade date")
    end = dates.delivery_completion or dates.delivery_commencement
    if isinstance(end, datetime):
        end = end.date()
    if end and determination_date <= end:
        raise SpotValidationError("Deferred determination must follow delivery")
    if instrument.pricing_terms.price_type == PriceType.FIXED and not instrument.pricing_terms.provisional_pricing:
        raise SpotValidationError("An already fixed price cannot be deferred")
    if dates.price_determination_date not in (None, determination_date):
        raise SpotValidationError("Changing an existing determination date requires an amendment")
    return replace(instrument, dates=replace(dates, price_determination_date=determination_date))
