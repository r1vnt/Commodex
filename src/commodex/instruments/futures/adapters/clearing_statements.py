"""Clearing-house holdings and variation from version 1 ``futures_holding`` records.

A statement is kept for reconciliation only: it never replaces the holding
or the variation derived from the ledger and settlement chain.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from ..resolution.reconciliation import ClearingStatement

__all__ = ["statement"]


def statement(data, source: str = "") -> ClearingStatement:
    return ClearingStatement(
        statement_id=data["statement_id"], account_id=data["account_id"], instrument_id=data["instrument_id"],
        session=date.fromisoformat(data["session"]), net_contracts=data["net_contracts"],
        received_at=datetime.fromisoformat(data["received_at"]),
        variation=Decimal(data["variation"]) if data.get("variation") is not None else None,
        currency=data.get("currency"), source=data.get("source", source))
