"""Executions from version 1 ``futures_trade`` records."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from ..base import FuturesTrade
from ..factory import FuturesFactory
from . import product_definitions

__all__ = ["trade"]


def trade(data) -> FuturesTrade:
    """One execution, with its full listed contract; without ``trade_id`` a deterministic id is derived."""
    terms = {}
    for key in ("trade_date", "clearing_date"):
        if key in data:
            terms[key] = date.fromisoformat(data[key])
    if data.get("off_tick"):
        terms["off_tick"] = True
    return FuturesFactory.trade(product_definitions.contract(data["contract"]), side=data["side"],
                                contracts=data["contracts"], price=Decimal(data["price"]),
                                account_id=data["account_id"], executed_at=datetime.fromisoformat(data["executed_at"]),
                                trade_id=data.get("trade_id"), **terms)
