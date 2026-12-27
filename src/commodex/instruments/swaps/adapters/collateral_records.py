"""Collateral and margin figures from supplied records (a collateral platform, agent or clearing house).

Each ``collateral_record`` becomes a :class:`~..collateral.records.CollateralRecord`.
Commodex records them; it does not calculate margin.
"""

from __future__ import annotations

from collections.abc import Iterable

from ..collateral.records import CollateralRecord
from ..exceptions import SwapValidationError
from .records import SwapRecord, adapt_record

__all__ = ["read_collateral_records"]


def read_collateral_records(records: Iterable) -> tuple[CollateralRecord, ...]:
    found = []
    for record in records:
        record = record if isinstance(record, SwapRecord) else adapt_record(record)
        if record.record_type != "collateral_record":
            raise SwapValidationError(f"Expected a collateral_record, not {record.record_type}")
        found.append(record.value)
    return tuple(found)
