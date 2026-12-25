"""Supplied margin requirements and margin account entries from version 1 records.

Requirements are inputs: Commodex never calculates an initial or maintenance
level. Entries are cash movements on the margin account (deposits,
withdrawals, settled variation, collateral interest).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from ..margin.account import MarginEntry
from ..margin.requirements import MarginRequirement

__all__ = ["entry", "requirement"]


def requirement(data, source: str = "") -> MarginRequirement:
    return MarginRequirement(
        requirement_id=data["requirement_id"], account_id=data["account_id"], currency=data["currency"],
        initial=Decimal(data["initial"]), maintenance=Decimal(data["maintenance"]),
        effective_at=datetime.fromisoformat(data["effective_at"]),
        received_at=datetime.fromisoformat(data["received_at"]), source=data.get("source", source),
        scope=data.get("scope", "account"), scope_id=data.get("scope_id"), version=data.get("version", 1),
        model_reference=data.get("model_reference", ""))


def entry(data, source: str = "") -> MarginEntry:
    return MarginEntry(
        entry_id=data["entry_id"], kind=data["kind"], effective_at=datetime.fromisoformat(data["effective_at"]),
        recorded_at=datetime.fromisoformat(data["recorded_at"]),
        amount=Decimal(data["amount"]) if data.get("amount") is not None else None,
        asset_id=data.get("asset_id"), cashflow_id=data.get("cashflow_id"), call_id=data.get("call_id"),
        note=data.get("note", source))
