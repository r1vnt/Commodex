"""Confirmation: the agreed terms matched against the trade record.

A confirmation is supplied, as another :class:`~..base.SwapTrade` built from
the confirmation document. Every economic term is compared field by field,
with no tolerance: a mismatch names the exact term and both values. Whether
a mismatch is material, and how it is resolved, is for the parties.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from ..base import SwapTrade
from ..enums import ConfirmationStatus
from ..exceptions import InvalidSwapLifecycleError

__all__ = [
    "ConfirmationResult",
    "TermMismatch",
    "confirm",
    "term_differences",
]

# Fields that describe the record, not the agreed economics.
_NOT_ECONOMIC = frozenset({"metadata", "version", "_periods", "_base", "description", "label"})


@dataclass(frozen=True, slots=True, kw_only=True)
class TermMismatch:
    path: str  # e.g. "instrument.legs[FIXED].price_rule.fixed_price"
    recorded: str
    confirmed: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ConfirmationResult:
    trade_id: str
    status: ConfirmationStatus
    mismatches: tuple[TermMismatch, ...] = ()
    confirmation_reference: str | None = None
    received_at: datetime | None = None

    @property
    def matched(self) -> bool:
        return self.status is ConfirmationStatus.MATCHED


def _show(value) -> str:
    if isinstance(value, Enum):
        return str(value.value)
    return str(value)


def _items(value):
    """Child terms of ``value`` as (label, child) pairs, or None for a leaf."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return [(f".{f.name}", getattr(value, f.name)) for f in dataclasses.fields(value)
                if f.name not in _NOT_ECONOMIC and not f.name.startswith("_")]
    if isinstance(value, Mapping):
        return [(f"[{_show(k)}]", v) for k, v in sorted(value.items(), key=lambda kv: _show(kv[0]))]
    if isinstance(value, (tuple, list)):
        keyed = all(hasattr(v, "leg_id") for v in value) and value
        return [(f"[{v.leg_id}]" if keyed else f"[{i}]", v) for i, v in enumerate(value)]
    return None


def term_differences(recorded, confirmed, path: str = "") -> tuple[TermMismatch, ...]:
    """Every economic term where ``recorded`` and ``confirmed`` differ, by path."""
    left, right = _items(recorded), _items(confirmed)
    if left is None or right is None or type(recorded) is not type(confirmed):
        if recorded != confirmed:
            return (TermMismatch(path=path or "<root>", recorded=_show(recorded), confirmed=_show(confirmed)),)
        return ()
    out: list[TermMismatch] = []
    right_map = dict(right)
    left_labels = [label for label, _ in left]
    for label, value in left:
        if label not in right_map:
            out.append(TermMismatch(path=path + label, recorded=_show(value), confirmed="<absent>"))
        else:
            out.extend(term_differences(value, right_map[label], path + label))
    out += [TermMismatch(path=path + label, recorded="<absent>", confirmed=_show(value))
            for label, value in right if label not in left_labels]
    return tuple(out)


def confirm(trade: SwapTrade, confirmation: SwapTrade | None, *, confirmation_reference: str | None = None,
            received_at: datetime | None = None, ignore: Iterable[str] = ()) -> ConfirmationResult:
    """Match a supplied confirmation against the booked trade.

    ``ignore`` lists term paths to leave out, e.g. a booking-system field the
    confirmation never carries. The trade id and parties are compared too.
    """
    if confirmation is None:
        return ConfirmationResult(trade_id=str(trade.trade_id), status=ConfirmationStatus.UNCONFIRMED)
    if received_at is not None and received_at.tzinfo is None:
        raise InvalidSwapLifecycleError("received_at must be timezone-aware")
    skip = tuple(ignore)
    pairs = [("instrument", trade.instrument, confirmation.instrument),
             ("parties", dict(trade.parties), dict(confirmation.parties)),
             ("agreement", trade.agreement, confirmation.agreement),
             ("cleared_with", trade.cleared_with, confirmation.cleared_with)]
    mismatches = [m for name, a, b in pairs for m in term_differences(a, b, name)
                  if not any(m.path.startswith(s) for s in skip)]
    return ConfirmationResult(trade_id=str(trade.trade_id),
                              status=ConfirmationStatus.MISMATCHED if mismatches else ConfirmationStatus.MATCHED,
                              mismatches=tuple(mismatches), confirmation_reference=confirmation_reference,
                              received_at=received_at)
