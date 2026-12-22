"""Querying and checking the output of :func:`~.allocation.allocate_settlement_payments`.

The allocation engine returns a flat list of signed allocation entries and
one position per obligation. This module indexes those entries by obligation
and by payment event, totals them per currency, and checks that a result is
internally consistent (:func:`check_allocation_integrity`), which is useful
after a result has been stored and reloaded, or built by hand.

:func:`explicit_allocation_plan` turns a ``{obligation_key: amount}`` mapping
into the :class:`~.allocation.ExplicitAllocationInstruction` list that the
``EXPLICIT_USER`` strategy expects, in a deterministic order.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from types import MappingProxyType

from ..identifiers import CurrencyCode
from ..money import _exact_decimal
from .allocation import AllocationResult, ExplicitAllocationInstruction, SettlementAllocationEntry

__all__ = (
    "allocations_by_event",
    "allocations_by_obligation",
    "allocation_totals",
    "check_allocation_integrity",
    "explicit_allocation_plan",
)

_ZERO = Decimal("0")


def _check(result: AllocationResult) -> None:
    if not isinstance(result, AllocationResult):
        raise TypeError(f"Expected AllocationResult, got {type(result).__name__}")


def allocations_by_obligation(result: AllocationResult) -> Mapping[str, tuple[SettlementAllocationEntry, ...]]:
    """Entries per obligation key, in allocation order. Obligations with no entries map to ``()``."""
    _check(result)
    acc: dict[str, list[SettlementAllocationEntry]] = {k: [] for k in result.positions}
    for entry in result.allocations:
        acc.setdefault(entry.target_obligation_key, []).append(entry)
    return MappingProxyType({k: tuple(v) for k, v in acc.items()})


def allocations_by_event(result: AllocationResult) -> Mapping[str, tuple[SettlementAllocationEntry, ...]]:
    """Entries per payment event id, in allocation order."""
    _check(result)
    acc: dict[str, list[SettlementAllocationEntry]] = {}
    for entry in result.allocations:
        acc.setdefault(entry.event_id, []).append(entry)
    return MappingProxyType({k: tuple(v) for k, v in acc.items()})


def allocation_totals(result: AllocationResult) -> Mapping[CurrencyCode, tuple[Decimal, Decimal, Decimal]]:
    """Per currency: ``(allocated, reversed, unallocated excess)``, all non-negative."""
    _check(result)
    acc: dict[CurrencyCode, list[Decimal]] = {}
    for entry in result.allocations:
        row = acc.setdefault(entry.currency, [_ZERO, _ZERO, _ZERO])
        row[0 if entry.signed_amount >= _ZERO else 1] += abs(entry.signed_amount)
    for credit in result.excess_credits:
        acc.setdefault(credit.currency, [_ZERO, _ZERO, _ZERO])[2] += credit.unallocated_amount
    return MappingProxyType({c: tuple(acc[c]) for c in sorted(acc, key=str)})  # type: ignore[misc]


def check_allocation_integrity(result: AllocationResult) -> tuple[str, ...]:
    """Inconsistencies between a result's entries and its positions; an empty tuple means none.

    Checks that every entry targets a known obligation in its currency, that
    allocation ids are unique and listed on the right position, and that each
    position's confirmed, reversed, net, outstanding and excess figures follow
    from its entries.
    """
    _check(result)
    issues: list[str] = []
    seen: set[str] = set()
    by_key = allocations_by_obligation(result)
    for entry in result.allocations:
        if entry.allocation_id in seen:
            issues.append(f"Duplicate allocation_id {entry.allocation_id}")
        seen.add(entry.allocation_id)
        pos = result.positions.get(entry.target_obligation_key)
        if pos is None:
            issues.append(f"{entry.allocation_id} targets unknown obligation {entry.target_obligation_key!r}")
        elif pos.currency != entry.currency:
            issues.append(f"{entry.allocation_id} is in {entry.currency} but {pos.obligation_key} is in {pos.currency}")
    for key, pos in result.positions.items():
        entries = by_key.get(key, ())
        confirmed = sum((e.signed_amount for e in entries if e.signed_amount >= _ZERO), _ZERO)
        reversed_ = sum((-e.signed_amount for e in entries if e.signed_amount < _ZERO), _ZERO)
        expected = {
            "confirmed_allocated": confirmed,
            "reversed_or_returned": reversed_,
            "net_allocated": confirmed - reversed_,
            "outstanding_amount": pos.effective_due_amount - (confirmed - reversed_),
            "effective_due_amount": pos.original_due_amount + pos.recognised_adjustments,
        }
        for name, value in expected.items():
            if getattr(pos, name) != value:
                issues.append(f"{key}: {name} is {getattr(pos, name)}, entries imply {value}")
        if pos.excess_credit_amount != max(-pos.outstanding_amount, _ZERO):
            issues.append(f"{key}: excess_credit_amount {pos.excess_credit_amount} does not match outstanding")
        if tuple(pos.allocation_ids) != tuple(e.allocation_id for e in entries):
            issues.append(f"{key}: allocation_ids do not match its entries")
    return tuple(issues)


def explicit_allocation_plan(
    event_id: str,
    amounts: Mapping[str, Decimal | int | str],
) -> tuple[ExplicitAllocationInstruction, ...]:
    """Instructions allocating ``event_id`` to each obligation key, sorted by key. Zero amounts are dropped."""
    out = []
    for key in sorted(amounts):
        amt = _exact_decimal(amounts[key], f"amounts[{key!r}]")
        if amt < _ZERO:
            raise ValueError(f"Allocation to {key!r} must be >= 0, got {amt}")
        if amt > _ZERO:
            out.append(ExplicitAllocationInstruction(event_id=event_id, target_obligation_key=key, allocated_amount=amt))
    return tuple(out)
