"""Trade-date assignment derives from declared overnight template offsets."""

from ..exchange_calendars import get_trade_date, get_trade_dates
from .session_templates import resolve_session_template


def resolve_trade_date_rule(product, day, **options):
    return tuple(
        (
            item.name,
            item.open_day_offset,
            item.close_day_offset,
            item.applicable_weekdays,
        )
        for item in resolve_session_template(product, day, **options)
    )


__all__ = ("get_trade_date", "get_trade_dates", "resolve_trade_date_rule")
