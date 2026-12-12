"""SHFE/related-venue night sessions do not inherit statutory working weekends.

Discovery is not evidence of a currently listed product or verified schedule.
"""

from .domain import ExchangeDomain

_DOMAIN = ExchangeDomain("shfe")
list_exchanges = _DOMAIN.list_exchanges
list_products = _DOMAIN.list_products
get_product_calendar = _DOMAIN.get_product_calendar
get_session = _DOMAIN.get_session
get_activity_calendar = _DOMAIN.get_activity_calendar
__all__ = (
    "get_activity_calendar",
    "get_product_calendar",
    "get_session",
    "list_exchanges",
    "list_products",
)
