"""Novation: the original forward ends and a replacement forward with the new party takes its place.

The library records the supplied legal outcome; it does not decide whether
the novation is valid. Once effective, the transferred obligations of the
original instrument are extinguished with ``by="novation"`` and the retained
ones stay with the original parties.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ..delivery.failures import extinguish
from ..exceptions import ForwardValidationError
from .assignment import CounterpartyTransfer, TransferKind

__all__ = ["NovationResult", "apply_novation", "novation"]


def novation(**fields) -> CounterpartyTransfer:
    return CounterpartyTransfer(kind=TransferKind.NOVATION, **fields)


@dataclass(frozen=True, slots=True)
class NovationResult:
    """Deliveries of the original instrument: extinguished by the novation, or retained."""

    extinguished: tuple
    retained: tuple


def apply_novation(transfer: CounterpartyTransfer, deliveries, *, at: datetime) -> NovationResult:
    """Extinguish the original instrument's transferred deliveries once the novation is effective.

    A delivery is transferred when its obligation id is listed as transferred,
    or, for a full novation, when it is not listed as retained.
    """
    if not isinstance(transfer, CounterpartyTransfer) or transfer.kind is not TransferKind.NOVATION:
        raise ForwardValidationError("Supply a novation")
    deliveries = tuple(deliveries)
    if not transfer.is_effective:
        return NovationResult((), deliveries)
    moved, kept = [], []
    for delivery in deliveries:
        key = delivery.obligation.obligation_id
        transferred = key in transfer.transferred_obligation_ids or (
            not transfer.is_partial and key not in transfer.retained_obligation_ids)
        if transferred:
            moved.append(extinguish(delivery, at=at, by="novation",
                                    reason=f"novated to {transfer.replacement_instrument_id}"))
        else:
            kept.append(delivery)
    return NovationResult(tuple(moved), tuple(kept))
