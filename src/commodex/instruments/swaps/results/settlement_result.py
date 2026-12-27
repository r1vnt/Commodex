"""Netting groups as Core settlement results.

Core's :class:`NettingGroupResult` describes a group by the obligations it
took in and the obligations it produced. A swap netting group maps onto it
directly: each leg period amount is an input obligation, and each payment
the group makes is a Core :class:`CashObligation`. An unresolved group
produces no output obligation, and its reasons say which leg is missing.
"""

from __future__ import annotations

from collections.abc import Iterable

from ....core.conventions.settlement.netting import NettingGroupResult
from ....core.conventions.settlement.types import CashObligation
from ..settlement.netting import NettingGroup

__all__ = ["NettingGroupResult", "group_key", "netting_group_result", "netting_group_results"]

CONVENTION_ID = "commodex.swaps.netting"
CONVENTION_VERSION = "1"


def group_key(group: NettingGroup) -> str:
    k = group.key
    parts = [k.payment_date.isoformat() if k.payment_date else "undated", k.currency, *k.parties]
    parts += [p for p in (k.agreement_id, k.netting_set_id, k.clearing_house) if p]
    return "|".join(parts)


def netting_group_result(group: NettingGroup, *, contract_id: str, convention_id: str = CONVENTION_ID,
                         reference_version: str = CONVENTION_VERSION) -> NettingGroupResult:
    """``group`` as a Core result: its leg amounts in, its payments out as cash obligations."""
    key = group_key(group)
    inputs = tuple(f"{contract_id}:{line.leg_id}:{line.period_id}" for line in group.lines)
    outputs = tuple(
        CashObligation(obligation_id=f"{contract_id}:{key}:{i}", contract_id=contract_id, payer_id=p.payer,
                       receiver_id=p.receiver, due_date=p.payment_date, convention_id=convention_id,
                       reference_version=reference_version, amount=p.amount, currency=p.currency)
        for i, p in enumerate(group.payments)) if group.payable else ()
    reasons = tuple(group.reasons) + tuple(f"missing {m}" for m in group.missing)
    return NettingGroupResult(group_key=key, input_obligation_ids=inputs, netted=group.netted and group.payable,
                              output_obligations=outputs, ineligibility_reasons=reasons)


def netting_group_results(groups: Iterable[NettingGroup], *, contract_id: str) -> tuple[NettingGroupResult, ...]:
    return tuple(netting_group_result(g, contract_id=contract_id) for g in groups)
