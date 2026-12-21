"""
CME Group offers futures, options, and cleared derivatives across all major asset classes—led 
by interest rates, equity indices, energy, agriculture, FX, metals, and crypto—traded electronically 
on CME Globex. Its product slate spans four main exchanges (CME, CBOT, NYMEX, and COMEX), with 
contract specs, ticker codes, and volume searchable on the CME Group Product Slate.

CME Group venues resolved independently from supplied product mappings.

Discovery is not evidence of a currently listed product or verified schedule.
"""

from .domain import ExchangeDomain

_DOMAIN = ExchangeDomain("cme")
list_exchanges = _DOMAIN.list_exchanges
list_products = _DOMAIN.list_products
get_product_calendar = _DOMAIN.get_product_calendar
get_session = _DOMAIN.get_session
get_activity_calendar = _DOMAIN.get_activity_calendar
__all__ = ("get_activity_calendar", "get_product_calendar", "get_session", "list_exchanges", "list_products",)
