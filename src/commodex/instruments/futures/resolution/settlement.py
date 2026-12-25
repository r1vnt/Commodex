"""Steps 3 and 4: settlement and margin.

Settlement: the latest settlement price visible at the cutoff (needed with
or without a holding) and, for a holding, its settlement chain with
corrections and variation. Margin: the supplied requirement, the recorded
balance and the call evaluation. Margin requirements are inputs; nothing is
calculated here.
"""

from __future__ import annotations

from datetime import date, datetime

from ..enums import ListingStatus
from ..exceptions import FuturesValidationError
from ..margin.calls import evaluate_call
from ..results.diagnostics import ComponentStatus, Severity
from ..results.settlement_result import MarginResult, SettlementChainResult
from ..settlement.chain import build_chain
from ..settlement.prices import (
    SettlementPrice,
    SettlementPriceBook,
    SettlementPriceKind,
)

__all__ = ["latest_settlement_price", "resolve_margin", "resolve_settlement"]


def latest_settlement_price(book: SettlementPriceBook | None, instrument_id: str, *, on: date,
                            known_at: datetime) -> SettlementPrice | None:
    """The latest daily settlement price for a session on or before ``on``, as known at ``known_at``."""
    if book is None:
        return None
    visible = [p for p in book.prices if p.instrument_id == instrument_id and p.kind is SettlementPriceKind.DAILY
               and p.session <= on and p.received_at <= known_at]
    return max(visible, key=lambda p: (p.session, p.version)) if visible else None


def resolve_settlement(state) -> SettlementChainResult:
    inputs, iid = state.inputs, str(state.instrument.instrument_id)
    latest = latest_settlement_price(inputs.prices, iid, on=state.as_of.date(), known_at=state.known_at)
    trading_started = state.contract.listing_status in (ListingStatus.TRADING, ListingStatus.EXPIRED,
                                                        ListingStatus.SUSPENDED)
    holding = state.holding
    if holding is None:
        if latest is None and trading_started:
            state.diagnose("settlement", "no_price", "no settlement price is known for this contract",
                           Severity.UNRESOLVED)
            return SettlementChainResult(status=ComponentStatus.UNRESOLVED)
        return SettlementChainResult(status=ComponentStatus.RESOLVED, latest_price=latest)
    sessions = tuple(s for s in inputs.sessions if s.session <= state.as_of.date())
    if not sessions or inputs.prices is None:
        if holding.long_contracts or holding.short_contracts or holding.expired_contracts:
            state.diagnose("settlement", "no_sessions", "a holding needs its clearing sessions and settlement prices "
                           "to build its settlement chain", Severity.UNRESOLVED)
            return SettlementChainResult(status=ComponentStatus.UNRESOLVED, latest_price=latest)
        return SettlementChainResult(status=ComponentStatus.NOT_APPLICABLE, latest_price=latest)
    for name in ("holder", "clearing_house"):
        if getattr(inputs, name) is None:
            raise FuturesValidationError(f"Building a settlement chain needs the {name.replace('_', ' ')}")
    chain = build_chain(chain_id=f"{inputs.account_id}:{iid}", instrument=state.instrument,
                        account_id=inputs.account_id, holder=inputs.holder, clearing_house=inputs.clearing_house,
                        sessions=sessions, prices=inputs.prices, ledger=inputs.ledger, known_at=state.known_at,
                        start=inputs.chain_start, initial_price=inputs.initial_price,
                        intraday_calls=inputs.intraday_calls)
    if chain.resolved:
        status = ComponentStatus.RESOLVED
    else:
        status = ComponentStatus.PARTIAL
        unsettled = [p.session.session.isoformat() for p in chain.periods if p.status.value != "settled"]
        state.diagnose("settlement", "unsettled_periods", f"periods not yet settled: {', '.join(unsettled)}",
                       Severity.UNRESOLVED)
    return SettlementChainResult(status=status, latest_price=latest, chain=chain)


def resolve_margin(state) -> MarginResult | None:
    inputs = state.inputs
    if inputs.margin_account is None:
        return None
    balance = inputs.margin_account.balance(state.as_of, known_at=state.known_at)
    if inputs.margin_requirements is None:
        state.diagnose("margin", "no_requirement", "no margin requirement supplied; no call can be evaluated",
                       Severity.UNRESOLVED)
        return MarginResult(status=ComponentStatus.PARTIAL, balance=balance)
    try:
        evaluation = evaluate_call(inputs.margin_account, inputs.margin_requirements, state.as_of,
                                   policy=inputs.call_policy, known_at=state.known_at)
    except FuturesValidationError as error:
        state.diagnose("margin", "call_not_evaluated", str(error), Severity.UNRESOLVED)
        return MarginResult(status=ComponentStatus.UNRESOLVED, balance=balance)
    if evaluation.calls:
        state.diagnose("margin", "call_due", f"margin call of {evaluation.call_amount} {balance.currency} is due",
                       Severity.WARNING)
    return MarginResult(status=ComponentStatus.RESOLVED, balance=balance, evaluation=evaluation)
