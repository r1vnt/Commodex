"""Point-in-time exchange calendar resolution over explicit product mappings."""
from .base import resolve_product_calendar, ProductCalendarHandle, explain_calendar_resolution, trace_calendar_resolution


def resolve_calendar_as_of(calendar, as_of):
    if not isinstance(calendar, ProductCalendarHandle): raise TypeError('Expected a product calendar handle.')
    return calendar._at(as_of)


def resolve_historical_calendar(product, day, *, as_of, **options): return resolve_product_calendar(product, day, as_of=as_of, **options)


__all__ = ('resolve_calendar_as_of', 'resolve_historical_calendar', 'explain_calendar_resolution', 'trace_calendar_resolution')
