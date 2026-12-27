"""Clearing records: a clearing house's acceptance of a bilateral swap, and its statements.

A ``clearing_record`` becomes a :class:`~..lifecycle.instructions.ClearingInstruction`;
applying it replaces the bilateral swap with two cleared swaps facing the
clearing house. A ``netting_group`` record from the clearing house is a
statement of a net payment, reconciled with :func:`reconcile_statement`.
Margin figures arrive as ``collateral_record`` records.
"""

from __future__ import annotations

from ..exceptions import SwapValidationError
from ..lifecycle.instructions import ClearingInstruction
from ..settlement.statements import NettingStatement, reconcile_statement
from .records import SwapRecord, adapt_record

__all__ = ["clearing_instruction", "netting_statement", "reconcile_statement"]


def _record(record, kind: str):
    found = record if isinstance(record, SwapRecord) else adapt_record(record)
    if found.record_type != kind:
        raise SwapValidationError(f"Expected a {kind} record, not {found.record_type}")
    return found.value


def clearing_instruction(record) -> ClearingInstruction:
    return _record(record, "clearing_record")


def netting_statement(record) -> NettingStatement:
    return _record(record, "netting_group")
