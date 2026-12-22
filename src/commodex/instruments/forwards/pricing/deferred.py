"""Keep deferred price determination independent of contractual performance."""

from dataclasses import replace
from datetime import date

from ..exceptions import ForwardValidationError


def deferred_price(contract, *, determination_date):
    if type(determination_date) is not date or contract.price_setting_date not in (None, determination_date):
        raise ForwardValidationError("Supply a consistent contractual determination date")
    return replace(contract, price_setting_date=determination_date)
