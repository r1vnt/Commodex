"""Periodic, multi-leg and interim settlement.

A multi-period or multi-leg forward settles each commitment on its own date,
gross. Netting happens only under an agreement (see :mod:`.netting`).

Interim settlement is not daily futures-style variation margin. It exists
only when the forward names an :class:`InterimSettlementArrangement`
(bilateral terms or a clearing house's rules), and the interim amounts are
supplied from that arrangement, not calculated here. The final settlement
then pays only what the interim amounts have not already settled.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from ...cashflows.money import Money
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from .final import final_settlement
from .records import ForwardSettlement, SettlementKind, SettlementStatus

__all__ = [
    "InterimAmount",
    "InterimArrangementKind",
    "InterimSettlementArrangement",
    "PeriodicSettlement",
    "interim_settlement",
    "settle_after_interim",
    "settle_periodic",
]


@dataclass(frozen=True, slots=True)
class PeriodicSettlement:
    settlements: tuple[ForwardSettlement, ...]

    @property
    def resolved(self) -> tuple[ForwardSettlement, ...]:
        return tuple(s for s in self.settlements if s.is_resolved)

    @property
    def unresolved(self) -> tuple[ForwardSettlement, ...]:
        return tuple(s for s in self.settlements if not s.is_resolved)

    @property
    def cashflows(self):
        return tuple(flow for s in self.settlements for flow in s.cashflows)

    @property
    def obligations(self):
        return tuple(o for s in self.settlements for o in s.obligations)


def settle_periodic(commitments, context, *, settlement_id: str, buyer, seller, payment_dates, inputs=None,
                    conversion=None, fx_fixings=None) -> PeriodicSettlement:
    """Settle each commitment of a package (or any iterable of forward contracts) on its own date.

    ``payment_dates``, ``inputs`` and ``fx_fixings`` are keyed by instrument id.
    One period's missing input never holds up another's settlement.
    """
    members = tuple(getattr(commitments, "commitments", commitments))
    if not members:
        raise ForwardValidationError("Supply at least one commitment")
    ids = [c.instrument.instrument_id for c in members]
    if len(ids) != len(set(ids)):
        raise ForwardValidationError("Duplicate commitment")
    inputs, fx_fixings = dict(inputs or {}), dict(fx_fixings or {})
    unknown = (set(inputs) | set(fx_fixings) | set(payment_dates)) - set(ids)
    if unknown:
        raise ForwardValidationError(f"Unknown commitments: {sorted(unknown)}")
    results = []
    for contract in members:
        key = contract.instrument.instrument_id
        if key not in payment_dates and not contract.instrument.periods.payment_dates:
            raise ForwardValidationError(f"Supply the payment date for {key}")
        results.append(final_settlement(
            contract, context, settlement_id=f"{settlement_id}:{key}", buyer=buyer, seller=seller,
            payment_date=payment_dates.get(key), kind=SettlementKind.PERIODIC, period_id=key,
            conversion=conversion, fx_fixing=fx_fixings.get(key), **inputs.get(key, {}),
        ))
    return PeriodicSettlement(tuple(results))


class InterimArrangementKind(StrEnum):
    BILATERAL = "bilateral"
    CLEARING = "clearing"


@dataclass(frozen=True, slots=True, kw_only=True)
class InterimSettlementArrangement:
    """The contractual or clearing terms that allow interim settlement of this forward."""

    arrangement_id: str
    kind: InterimArrangementKind
    agreement_id: str | None = None
    clearing_house_id: str | None = None
    description: str = ""

    def __post_init__(self):
        object.__setattr__(self, "arrangement_id", _text(self.arrangement_id, "arrangement_id"))
        object.__setattr__(self, "kind", InterimArrangementKind(self.kind))
        if self.kind is InterimArrangementKind.CLEARING and not self.clearing_house_id:
            raise ForwardValidationError("A clearing arrangement names its clearing house")
        if self.kind is InterimArrangementKind.BILATERAL and not self.agreement_id:
            raise ForwardValidationError("A bilateral arrangement names its agreement")


@dataclass(frozen=True, slots=True, kw_only=True)
class InterimAmount:
    """An interim amount supplied by the arrangement, signed from the contract holder's side."""

    amount_id: str
    arrangement_id: str
    amount: Money
    value_date: date
    source: str

    def __post_init__(self):
        object.__setattr__(self, "amount_id", _text(self.amount_id, "amount_id"))
        object.__setattr__(self, "source", _text(self.source, "source"))
        if not isinstance(self.amount, Money) or type(self.value_date) is not date:
            raise ForwardValidationError("An interim amount needs Money and a value date")


def interim_settlement(contract, arrangement: InterimSettlementArrangement, amount: InterimAmount, *, buyer,
                       seller) -> ForwardSettlement:
    """Record one supplied interim amount as its own settlement under the arrangement."""
    from .cash import cash_transfer
    from .records import holder_parties

    _check_interim(arrangement, (amount,))
    perspective, counterparty = holder_parties(contract.direction, buyer, seller)
    flows, obligations = (), ()
    if amount.amount.amount != 0:
        obligation, flow = cash_transfer(
            cashflow_id=f"{amount.amount_id}:cashflow", obligation_id=f"{amount.amount_id}:payment",
            instrument_id=contract.instrument.instrument_id, amount=amount.amount, perspective=perspective,
            counterparty=counterparty, payment_date=amount.value_date, cashflow_type="periodic_settlement",
            attributes={"interim_arrangement": arrangement.arrangement_id, "source": amount.source},
        )
        flows, obligations = (flow,), (obligation,)
    return ForwardSettlement(
        settlement_id=amount.amount_id, kind=SettlementKind.INTERIM, status=SettlementStatus.FINAL,
        instrument_id=contract.instrument.instrument_id, perspective=perspective, counterparty=counterparty,
        amount=amount.amount, payment_date=amount.value_date, cashflows=flows, obligations=obligations,
    )


def settle_after_interim(contract, context, *, arrangement: InterimSettlementArrangement, interim_amounts,
                         settlement_id: str, buyer, seller, payment_date=None, **inputs) -> ForwardSettlement:
    """Final settlement net of the interim amounts already settled under ``arrangement``."""
    amounts = tuple(interim_amounts)
    _check_interim(arrangement, amounts)
    recognised = None
    for item in amounts:
        recognised = item.amount if recognised is None else recognised + item.amount
    return final_settlement(contract, context, settlement_id=settlement_id, buyer=buyer, seller=seller,
                            payment_date=payment_date, recognised=recognised, **inputs)


def _check_interim(arrangement, amounts):
    if not isinstance(arrangement, InterimSettlementArrangement):
        raise ForwardValidationError("Interim settlement needs a contractual or clearing arrangement")
    if not all(isinstance(a, InterimAmount) for a in amounts):
        raise ForwardValidationError("Expected interim amounts")
    if any(a.arrangement_id != arrangement.arrangement_id for a in amounts):
        raise ForwardValidationError("An interim amount belongs to another arrangement")
    if len({a.amount_id for a in amounts}) != len(amounts):
        raise ForwardValidationError("Duplicate interim amount")
    if len({a.amount.currency for a in amounts}) > 1:
        raise ForwardValidationError("Interim amounts must share one currency")
