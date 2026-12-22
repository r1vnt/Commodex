"""Monetary settlement obligations: construction, party positions and exact splits.

:class:`CashObligation` always carries a non-negative amount and expresses the
sign through who pays. These helpers build obligations from signed amounts and
report each party's position from a set of obligations.

They are **analytics, not netting**. A balance shows what a party owes or is
owed in aggregate, but it never replaces the gross obligations. Discharging
obligations net requires contractual eligibility, which only
:func:`~.netting.net_obligations` decides. Currencies are never summed together.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from .base import (
    default_obligation_id,
    exact_date,
    finite_decimal,
    optional_text,
    require_text,
    resolve_direction,
)
from .enums import SettlementEvent
from .protocols import VersionedSettlementConvention
from .types import CashObligation, SettlementObligation

__all__ = [
    "bilateral_cash_positions",
    "cash_balances",
    "cash_obligation_from_amount",
    "cash_totals_by_currency",
    "signed_cash_amount",
    "split_cash_obligation",
]


def _cash(obligations: Iterable[SettlementObligation]) -> tuple[CashObligation, ...]:
    items = tuple(obligations)
    if not all(isinstance(ob, SettlementObligation) for ob in items):
        raise TypeError("Expected SettlementObligation instances")
    return tuple(ob for ob in items if isinstance(ob, CashObligation))


def cash_obligation_from_amount(
    signed_amount: Decimal | int,
    *,
    convention: VersionedSettlementConvention,
    contract_id: str,
    positive_payer: str,
    positive_receiver: str,
    due_date: date,
    currency: str,
    event: SettlementEvent | str = SettlementEvent.FINAL_SETTLEMENT,
    obligation_id: str | None = None,
    emit_zero: bool = False,
) -> CashObligation | None:
    """Build an obligation from a signed amount, or ``None`` for zero.

    A positive amount is paid by ``positive_payer`` to ``positive_receiver``.
    A negative amount reverses them. The default id follows the evaluators'
    ``"{contract}:{event}:{due}:cash"`` form.
    """
    if not isinstance(convention, VersionedSettlementConvention):
        raise TypeError("convention needs convention_id and version attributes")
    direction = resolve_direction(
        signed_amount, positive_payer=positive_payer, positive_receiver=positive_receiver
    )
    if direction.magnitude == 0 and not emit_zero:
        return None
    ob_id = optional_text(obligation_id, "obligation_id") or default_obligation_id(
        contract_id, event, due_date, "cash"
    )
    return CashObligation(
        obligation_id=ob_id,
        contract_id=require_text(contract_id, "contract_id"),
        payer_id=direction.payer_id,
        receiver_id=direction.receiver_id,
        due_date=exact_date(due_date, "due_date"),
        convention_id=convention.convention_id,
        reference_version=convention.version,
        amount=direction.magnitude,
        currency=require_text(currency, "currency"),
    )


def signed_cash_amount(obligation: CashObligation, party_id: str) -> Decimal:
    """``+amount`` if ``party_id`` receives, ``-amount`` if it pays, else zero."""
    if not isinstance(obligation, CashObligation):
        raise TypeError("Expected CashObligation")
    party = require_text(party_id, "party_id")
    if party == obligation.receiver_id:
        return obligation.amount
    if party == obligation.payer_id:
        return -obligation.amount
    return Decimal(0)


def cash_balances(
    obligations: Iterable[SettlementObligation],
) -> Mapping[tuple[str, str], Decimal]:
    """Net position per ``(party, currency)``: positive means net receivable.

    Physical obligations are ignored. Each currency's balances sum to zero.
    """
    balances: dict[tuple[str, str], Decimal] = {}
    for ob in _cash(obligations):
        balances[(ob.receiver_id, ob.currency)] = balances.get((ob.receiver_id, ob.currency), Decimal(0)) + ob.amount
        balances[(ob.payer_id, ob.currency)] = balances.get((ob.payer_id, ob.currency), Decimal(0)) - ob.amount
    return MappingProxyType(dict(sorted(balances.items())))


def bilateral_cash_positions(
    obligations: Iterable[SettlementObligation],
) -> Mapping[tuple[str, str, str], Decimal]:
    """Signed position per ``(party_a, party_b, currency)`` with ``party_a < party_b``.

    Positive means ``party_b`` owes ``party_a`` on balance.
    """
    positions: dict[tuple[str, str, str], Decimal] = {}
    for ob in _cash(obligations):
        a, b = sorted((ob.payer_id, ob.receiver_id))
        signed = ob.amount if ob.receiver_id == a else -ob.amount
        key = (a, b, ob.currency)
        positions[key] = positions.get(key, Decimal(0)) + signed
    return MappingProxyType(dict(sorted(positions.items())))


def cash_totals_by_currency(obligations: Iterable[SettlementObligation]) -> Mapping[str, Decimal]:
    """Gross amount per currency (the sum of all payments, regardless of direction)."""
    totals: dict[str, Decimal] = {}
    for ob in _cash(obligations):
        totals[ob.currency] = totals.get(ob.currency, Decimal(0)) + ob.amount
    return MappingProxyType(dict(sorted(totals.items())))


def split_cash_obligation(
    obligation: CashObligation,
    amounts: Sequence[Decimal | int] | Mapping[str, Decimal | int],
) -> tuple[CashObligation, ...]:
    """Partition one obligation into parts that sum exactly to its amount.

    Pass a sequence (ids become ``"{id}#1"``, ``"{id}#2"`` and so on) or a
    mapping of id suffix to amount. Parts must be non-negative. Use this for
    instalments or allocations. Rounding is the caller's decision.
    """
    if not isinstance(obligation, CashObligation):
        raise TypeError("Expected CashObligation")
    if isinstance(amounts, Mapping):
        parts: list[tuple[str, Any]] = [(require_text(k, "part id"), v) for k, v in amounts.items()]
    else:
        parts = [(str(i), v) for i, v in enumerate(amounts, start=1)]
    if not parts:
        raise ValueError("Supply at least one part")
    values = [(suffix, finite_decimal(v, "part amount", allow_negative=False)) for suffix, v in parts]
    total = sum((v for _, v in values), Decimal(0))
    if total != obligation.amount:
        raise ValueError(f"Parts sum to {total}, not the obligation amount {obligation.amount}")
    if len({s for s, _ in values}) != len(values):
        raise ValueError("Part ids must be unique")
    return tuple(
        CashObligation(
            obligation_id=f"{obligation.obligation_id}#{suffix}",
            contract_id=obligation.contract_id,
            payer_id=obligation.payer_id,
            receiver_id=obligation.receiver_id,
            due_date=obligation.due_date,
            convention_id=obligation.convention_id,
            reference_version=obligation.reference_version,
            amount=value,
            currency=obligation.currency,
        )
        for suffix, value in values
    )
