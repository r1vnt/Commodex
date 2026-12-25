"""Published settlement prices and their revisions from version 1 records.

A correction is a later version of a price already published for the same
session; it must say why it was revised. Neither record changes an earlier
version: the settlement chain links the correction to its original period.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from ..exceptions import InvalidSettlementCorrectionError
from ..settlement.prices import SettlementPrice

__all__ = ["correction", "price"]


def price(data, source: str = "") -> SettlementPrice:
    return SettlementPrice(
        instrument_id=data["instrument_id"], session=date.fromisoformat(data["session"]),
        price=Decimal(data["price"]), published_at=datetime.fromisoformat(data["published_at"]),
        received_at=datetime.fromisoformat(data["received_at"]), version=data.get("version", 1),
        kind=data.get("kind", "daily"), source=data.get("source", source), reason=data.get("reason", ""))


def correction(data, source: str = "") -> SettlementPrice:
    if data.get("version", 1) < 2 or not data.get("reason"):
        raise InvalidSettlementCorrectionError("A settlement correction is version 2 or later and states a reason")
    return price(data, source)
