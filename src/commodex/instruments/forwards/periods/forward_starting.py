"""Bind delivery and benchmark tenors at commitment time."""

from dataclasses import replace

from ..exceptions import ForwardValidationError
from .delivery_periods import resolve_delivery_period
from .pricing_periods import resolve_forward_pricing_period


def bind_periods(instrument, *, context, delivery=None, pricing=None, pricing_context=None, **dates):
    """Retain existing anchors. Changing a booked window requires an explicit amendment."""
    periods = instrument.periods
    if delivery is not None:
        dates["delivery"] = resolve_delivery_period(delivery, context=context)
    if pricing is not None:
        dates["pricing"] = resolve_forward_pricing_period(pricing, context=pricing_context or context)
    for name in ("delivery", "pricing"):
        if name in dates and getattr(periods, name) not in (None, dates[name]):
            raise ForwardValidationError(f"Already bound {name} period")
    return replace(instrument, periods=replace(periods, **dates))
