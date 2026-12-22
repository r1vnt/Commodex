"""Gross or net settlement of forward cashflows.

Gross is the default: every settlement pays separately. Net settlement
offsets amounts only under a supplied, enforceable netting agreement; the
Cashflows netting engine does the arithmetic and keeps every gross cashflow
on the net instruction it produced.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum

from ...cashflows.aggregation.payment_netting import (
    PaymentNettingRun,
    run_payment_netting,
)
from ...cashflows.references import AgreementReference
from ..exceptions import ForwardValidationError
from .records import ForwardSettlement

__all__ = ["NetSettlement", "SettlementMode", "settle", "under_agreement"]


class SettlementMode(StrEnum):
    GROSS = "gross"
    NET = "net"


def under_agreement(settlement: ForwardSettlement, agreement_id: str, *, agreement_type: str | None = None):
    """Tag a settlement's cashflows with the agreement that governs them."""
    reference = AgreementReference(agreement_id=agreement_id, agreement_type=agreement_type)
    flows = tuple(replace(flow, metadata=replace(flow.metadata, agreement_reference=reference))
                  for flow in settlement.cashflows)
    return replace(settlement, cashflows=flows)


@dataclass(frozen=True, slots=True)
class NetSettlement:
    mode: SettlementMode
    gross: tuple
    run: PaymentNettingRun | None = None

    @property
    def instructions(self):
        return self.run.net_instructions if self.run else ()

    @property
    def gross_payments(self):
        """Cashflows that still pay gross: all of them in gross mode, the uncovered ones in net mode."""
        return self.run.gross_settlement if self.run else self.gross


def settle(settlements, *, mode: SettlementMode = SettlementMode.GROSS, agreements=(), perspective_party=None,
           instruction_id_prefix: str = "NET") -> NetSettlement:
    mode = SettlementMode(mode)
    flows = tuple(flow for s in settlements for flow in (s.cashflows if isinstance(s, ForwardSettlement) else (s,)))
    if mode is SettlementMode.GROSS:
        return NetSettlement(mode, flows)
    agreements = tuple(agreements)
    if not agreements:
        raise ForwardValidationError("Net settlement requires a contractual netting agreement")
    run = run_payment_netting(flows, agreements, perspective_party=perspective_party,
                              instruction_id_prefix=instruction_id_prefix)
    return NetSettlement(mode, flows, run)
