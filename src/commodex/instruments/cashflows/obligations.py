"""Cashflows grouped by the settlement obligation they discharge, and bridges to settlement layers.

A contract obligation (``CashFlow.obligation_id``) can be paid through several
cashflows: a provisional invoice, a quality adjustment, a final true-up. This
module:

* groups and summarises cashflows per obligation;
* builds the :class:`~.settlement.allocation.SettlementObligation` records that
  payment allocation works against, one per obligation, currency and payer to
  receiver direction. Amounts are added up gross and never netted, because
  netting needs an agreement (:mod:`.aggregation.payment_netting`);
* converts between a cashflow and the convention layer's
  :class:`~commodex.core.conventions.settlement.CashObligation`, so evaluator
  output can enter the cashflow ledger and back.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from types import MappingProxyType

from ...core.conventions.settlement import CashObligation, VersionedSettlementConvention
from .amounts import KnownAmount
from .base import CashFlow
from .enums import CashFlowDirection, CashFlowStatus, CashFlowType
from .exceptions import CashFlowValidationError, UnresolvedCashFlowError
from .identifiers import CashFlowId, CurrencyCode, InstrumentId, ObligationId
from .references import PartyReference
from .settlement.allocation import SettlementObligation

__all__ = [
    "UNASSIGNED_OBLIGATION",
    "ObligationSummary",
    "cashflows_by_obligation",
    "from_core_cash_obligation",
    "settlement_obligations_from_cashflows",
    "summarise_obligations",
    "to_core_cash_obligation",
]

UNASSIGNED_OBLIGATION = "unassigned"
"""Group key for cashflows with no ``obligation_id``."""

_ZERO = Decimal("0")
_INACTIVE = frozenset({CashFlowStatus.CANCELLED, CashFlowStatus.SUPERSEDED, CashFlowStatus.REVERSED})


def _obligation_key(cf: CashFlow) -> str:
    return str(cf.obligation_id) if cf.obligation_id is not None else UNASSIGNED_OBLIGATION


def _check(cashflows: Iterable[CashFlow], exclude_inactive: bool) -> list[CashFlow]:
    out = []
    for cf in cashflows:
        if not isinstance(cf, CashFlow):
            raise TypeError(f"Expected CashFlow, got {type(cf).__name__}")
        if not (exclude_inactive and cf.status in _INACTIVE):
            out.append(cf)
    return out


def cashflows_by_obligation(
    cashflows: Iterable[CashFlow],
    *,
    exclude_inactive: bool = True,
) -> Mapping[str, tuple[CashFlow, ...]]:
    """Group by ``obligation_id``, sorted; flows without one go under ``"unassigned"``."""
    groups: dict[str, list[CashFlow]] = {}
    for cf in _check(cashflows, exclude_inactive):
        groups.setdefault(_obligation_key(cf), []).append(cf)
    return MappingProxyType({k: tuple(groups[k]) for k in sorted(groups)})


@dataclass(frozen=True, slots=True)
class ObligationSummary:
    """What one obligation amounts to in one currency.

    ``net_amount`` is signed for the perspective party (or by cashflow
    direction). ``is_settled`` is True only when every cashflow is settled.
    """

    obligation_key: str
    currency: CurrencyCode
    net_amount: Decimal
    cashflow_ids: tuple[CashFlowId, ...]
    unresolved_ids: tuple[CashFlowId, ...]
    first_payment_date: date | None
    last_payment_date: date | None
    is_settled: bool

    @property
    def is_fully_determined(self) -> bool:
        return not self.unresolved_ids


def summarise_obligations(
    cashflows: Iterable[CashFlow],
    *,
    perspective_party: PartyReference | str | None = None,
    exclude_inactive: bool = True,
) -> tuple[ObligationSummary, ...]:
    """One summary per obligation and currency, ordered by obligation then currency."""
    out: list[ObligationSummary] = []
    for key, members in cashflows_by_obligation(cashflows, exclude_inactive=exclude_inactive).items():
        by_ccy: dict[CurrencyCode, list[CashFlow]] = {}
        for cf in members:
            by_ccy.setdefault(cf.currency, []).append(cf)
        for ccy in sorted(by_ccy, key=str):
            group = by_ccy[ccy]
            net = _ZERO
            unresolved = []
            for cf in group:
                if perspective_party is not None and cf.payer is not None and cf.receiver is not None:
                    signed = cf.signed_amount_for_party(perspective_party)
                else:
                    signed = cf.signed_amount
                if signed is None:
                    unresolved.append(cf.cashflow_id)
                else:
                    net += signed
            dates = sorted(d for d in (cf.effective_payment_date for cf in group) if d is not None)
            out.append(ObligationSummary(
                key, ccy, net, tuple(cf.cashflow_id for cf in group), tuple(unresolved),
                dates[0] if dates else None, dates[-1] if dates else None,
                all(cf.is_settled for cf in group),
            ))
    return tuple(out)


def settlement_obligations_from_cashflows(
    cashflows: Iterable[CashFlow],
    *,
    exclude_inactive: bool = True,
    exclude_settled: bool = True,
    priority_rank: int = 100,
) -> tuple[SettlementObligation, ...]:
    """Allocation targets: one per obligation, currency, payer and receiver.

    Cashflows sharing all four are added up (gross, same direction). A due
    date is the earliest effective payment date in the group. A cashflow with
    no ``obligation_id`` becomes its own obligation, keyed by cashflow id.

    Raises :class:`UnresolvedCashFlowError` for a cashflow without a resolved
    amount, and :class:`CashFlowValidationError` when payer or receiver is missing.
    """
    groups: dict[tuple[str, str, str, str], list[CashFlow]] = {}
    for cf in _check(cashflows, exclude_inactive):
        if exclude_settled and cf.is_settled:
            continue
        if not cf.is_resolved or cf.amount.value is None:
            raise UnresolvedCashFlowError(
                f"Cashflow {cf.cashflow_id!s} has no resolved amount to settle", cashflow_id=cf.cashflow_id,
            )
        if cf.payer is None or cf.receiver is None:
            raise CashFlowValidationError(
                f"Cashflow {cf.cashflow_id!s} needs payer and receiver to settle", cashflow_id=cf.cashflow_id,
            )
        if cf.amount.value == _ZERO:
            continue
        ob = str(cf.obligation_id) if cf.obligation_id is not None else f"cashflow:{cf.cashflow_id}"
        groups.setdefault((ob, str(cf.currency), cf.payer.party_id, cf.receiver.party_id), []).append(cf)

    out = []
    for (ob, ccy, payer_id, receiver_id), members in sorted(groups.items()):
        first = members[0]
        dates = [d for d in (cf.effective_payment_date for cf in members) if d is not None]
        single = len(members) == 1
        out.append(SettlementObligation(
            obligation_key=f"{ob}:{ccy}:{payer_id}->{receiver_id}",
            currency=CurrencyCode(ccy),
            due_amount=sum((cf.amount.value for cf in members), _ZERO),
            due_date=min(dates) if dates else None,
            payer=first.payer,
            receiver=first.receiver,
            cashflow_id=first.cashflow_id if single else None,
            obligation_id=first.obligation_id,
            priority_rank=priority_rank,
            description=None if single else f"{len(members)} cashflows",
        ))
    return tuple(out)


def to_core_cash_obligation(
    cashflow: CashFlow,
    *,
    convention: VersionedSettlementConvention,
    contract_id: str | None = None,
) -> CashObligation:
    """Express a resolved, dated cashflow with both parties as a convention-layer cash obligation.

    ``contract_id`` defaults to the instrument id, and the obligation id to the
    cashflow's ``obligation_id`` or else its cashflow id.
    """
    if not cashflow.is_resolved or cashflow.amount.value is None:
        raise UnresolvedCashFlowError(
            f"Cashflow {cashflow.cashflow_id!s} has no resolved amount", cashflow_id=cashflow.cashflow_id,
        )
    if cashflow.payer is None or cashflow.receiver is None:
        raise CashFlowValidationError(
            f"Cashflow {cashflow.cashflow_id!s} needs payer and receiver", cashflow_id=cashflow.cashflow_id,
        )
    due = cashflow.effective_payment_date
    if due is None:
        raise CashFlowValidationError(
            f"Cashflow {cashflow.cashflow_id!s} has no payment date", cashflow_id=cashflow.cashflow_id,
            field="payment_date",
        )
    return CashObligation(
        obligation_id=str(cashflow.obligation_id or cashflow.cashflow_id),
        contract_id=contract_id or str(cashflow.instrument_id),
        payer_id=cashflow.payer.party_id,
        receiver_id=cashflow.receiver.party_id,
        due_date=due,
        convention_id=convention.convention_id,
        reference_version=convention.version,
        amount=cashflow.amount.value,
        currency=str(cashflow.currency),
    )


def from_core_cash_obligation(
    obligation: CashObligation,
    *,
    perspective_party: PartyReference | str,
    instrument_id: InstrumentId | str | None = None,
    cashflow_id: CashFlowId | str | None = None,
    cashflow_type: CashFlowType = CashFlowType.FINAL_SETTLEMENT,
) -> CashFlow:
    """Turn a convention-layer cash obligation into a cashflow seen by ``perspective_party``.

    The party must be the obligation's payer (direction PAY) or receiver
    (RECEIVE). The obligation id is kept as ``obligation_id``, and the cashflow
    id defaults to it as well.
    """
    if not isinstance(obligation, CashObligation):
        raise TypeError(f"Expected CashObligation, got {type(obligation).__name__}")
    pid = perspective_party.party_id if isinstance(perspective_party, PartyReference) else str(perspective_party)
    if pid == obligation.receiver_id:
        direction = CashFlowDirection.RECEIVE
    elif pid == obligation.payer_id:
        direction = CashFlowDirection.PAY
    else:
        raise CashFlowValidationError(
            f"Party {pid!r} is neither payer nor receiver of obligation {obligation.obligation_id!r}",
            field="perspective_party",
        )
    ccy = CurrencyCode(obligation.currency)
    return CashFlow(
        cashflow_id=CashFlowId(str(cashflow_id or obligation.obligation_id)),
        instrument_id=InstrumentId(str(instrument_id or obligation.contract_id)),
        cashflow_type=cashflow_type,
        amount=KnownAmount(value=obligation.amount, currency=ccy),
        currency=ccy,
        direction=direction,
        payment_date=obligation.due_date,
        payer=PartyReference(party_id=obligation.payer_id),
        receiver=PartyReference(party_id=obligation.receiver_id),
        obligation_id=ObligationId(obligation.obligation_id),
    )
