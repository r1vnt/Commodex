"""Separate commencement from future price setting."""

from dataclasses import replace
from datetime import date

from ..exceptions import ForwardValidationError


def forward_starting(contract, *, effective_date, price_setting_date=None):
    instrument = contract.instrument
    if type(effective_date) is not date or effective_date <= instrument.trade_date:
        raise ForwardValidationError("Forward start must follow the commitment")
    if instrument.effective_date not in (None, effective_date):
        raise ForwardValidationError("Conflicting forward commencement")
    if price_setting_date and contract.price_setting_date not in (None, price_setting_date):
        raise ForwardValidationError("Conflicting price setting dates")
    return replace(contract, instrument=replace(instrument, effective_date=effective_date),
                   price_setting_date=price_setting_date or contract.price_setting_date)
