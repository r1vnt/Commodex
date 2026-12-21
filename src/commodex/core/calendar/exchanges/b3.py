"""
B3 (Brasil Bolsa Balcão), Brazil's primary exchange, offers commodity derivatives across agriculture, 
biofuels, and precious metals—primarily through futures, options on futures, spreads, and select ETFs. 
You can explore the full lineup on the B3 Commodities page or browse broader exchange offerings via B3 
Products and Services.

B3 commodity product rules require explicit source-backed assignments.
Discovery is not evidence of a currently listed product or verified schedule.
"""

from .domain import ExchangeDomain

_DOMAIN = ExchangeDomain("b3")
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
