"""Expiry outcomes: how each account's contracts left a listed contract.

Every closing event in the ledger is attributed to one outcome:

==============================  ===============================================
Outcome                         Ledger events
==============================  ===============================================
Closed before expiry            Trades and offsets that reduce the holding
Cash settled                    ``CASH_EXPIRY`` at the final settlement price
Delivered                       ``DELIVERY_ASSIGNMENT``, with its obligations
Exchanged for related position  A closing ``EXCHANGE_FOR_RELATED``; the related
                                leg stays open outside this contract
Cascaded                        ``CASCADE_OUT``; children open at the same price
Terminated early                ``EARLY_TERMINATION`` at a supplied price
==============================  ===============================================

Contracts transferred to another account are not an outcome: the position
continues there. They are reported separately as ``transferred_out``.

Outcomes describe the account's final position: the contracts it held from
the last time it was flat until it was flat again (or until now). Earlier
round trips are kept separately in ``lifetime`` for audit.

The final variation is read from the account's settlement chain, never
recalculated here, so the one variation engine stays the only source.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from ...base.types import InstrumentReference
from ..base import FuturesInstrument
from ..enums import FinalSettlementStyle, PositionEventKind
from ..exceptions import (
    FuturesHoldingError,
    FuturesValidationError,
    InvalidFuturesPriceError,
)
from ..positions.ledger import PositionEvent, PositionLedger
from ..settlement.chain import PeriodStatus, SettlementChain
from ..settlement.final import (
    DeliveryInvoiceAmount,
    FinalPrice,
    FinalPriceKind,
    delivery_invoice_amount,
)
from ..types import exact_decimal

__all__ = [
    "AccountExpiry",
    "ExpiryOutcome",
    "ExpiryReport",
    "FinalVariationStatus",
    "OutcomePart",
    "expiry_report",
    "require_flat",
    "settle_cash_expiry",
    "terminate_early",
]


class ExpiryOutcome(StrEnum):
    CLOSED_BEFORE_EXPIRY = "closed_before_expiry"
    CASH_SETTLED = "cash_settled"
    DELIVERED = "delivered"
    EXCHANGED_FOR_RELATED = "exchanged_for_related"
    CASCADED = "cascaded"
    TERMINATED_EARLY = "terminated_early"


_BY_KIND = {
    PositionEventKind.TRADE: ExpiryOutcome.CLOSED_BEFORE_EXPIRY,
    PositionEventKind.OFFSET: ExpiryOutcome.CLOSED_BEFORE_EXPIRY,
    PositionEventKind.OPTION_EXERCISE: ExpiryOutcome.CLOSED_BEFORE_EXPIRY,
    PositionEventKind.CASH_EXPIRY: ExpiryOutcome.CASH_SETTLED,
    PositionEventKind.DELIVERY_ASSIGNMENT: ExpiryOutcome.DELIVERED,
    PositionEventKind.EXCHANGE_FOR_RELATED: ExpiryOutcome.EXCHANGED_FOR_RELATED,
    PositionEventKind.CASCADE_OUT: ExpiryOutcome.CASCADED,
    PositionEventKind.EARLY_TERMINATION: ExpiryOutcome.TERMINATED_EARLY,
}
_AT_EXPIRY = frozenset({ExpiryOutcome.CASH_SETTLED, ExpiryOutcome.DELIVERED, ExpiryOutcome.EXCHANGED_FOR_RELATED,
                        ExpiryOutcome.CASCADED, ExpiryOutcome.TERMINATED_EARLY})


class FinalVariationStatus(StrEnum):
    SETTLED = "settled"
    UNRESOLVED = "unresolved"  # the final period is not yet struck
    NOT_SUPPLIED = "not_supplied"  # no settlement chain was given for the account
    NOT_APPLICABLE = "not_applicable"  # nothing was held into expiry


@dataclass(frozen=True, slots=True, kw_only=True)
class OutcomePart:
    """The contracts one outcome took out of the account."""

    outcome: ExpiryOutcome
    long_closed: int
    short_closed: int
    event_ids: tuple[str, ...]
    obligation_ids: tuple[str, ...] = ()
    related: tuple[InstrumentReference, ...] = ()  # EFR legs or cascade children's parent link
    prices: tuple[Decimal, ...] = ()

    @property
    def contracts(self) -> int:
        return self.long_closed + self.short_closed


@dataclass(frozen=True, slots=True, kw_only=True)
class AccountExpiry:
    account_id: str
    instrument_id: str
    parts: tuple[OutcomePart, ...]
    held_into_expiry: bool
    final_variation: Decimal | None
    final_variation_status: FinalVariationStatus
    invoices: tuple[tuple[str, DeliveryInvoiceAmount], ...] = ()  # (side, invoice): long pays, short receives
    remaining_long: int = 0
    remaining_short: int = 0
    transferred_out: tuple[OutcomePart, ...] = ()  # contracts moved to other accounts, by event
    lifetime: tuple[OutcomePart, ...] = ()  # every closing over the account's whole history
    diagnostics: tuple[str, ...] = ()

    @property
    def outcomes(self) -> tuple[ExpiryOutcome, ...]:
        return tuple(p.outcome for p in self.parts)

    @property
    def principal_outcome(self) -> ExpiryOutcome | None:
        """The outcome of contracts held into expiry, if exactly one applies."""
        final = [p.outcome for p in self.parts if p.outcome in _AT_EXPIRY]
        if len(final) == 1:
            return final[0]
        if not final and self.parts and not self.held_into_expiry:
            return ExpiryOutcome.CLOSED_BEFORE_EXPIRY
        return None

    @property
    def is_flat(self) -> bool:
        return not self.remaining_long and not self.remaining_short

    def part(self, outcome: ExpiryOutcome | str) -> OutcomePart | None:
        outcome = ExpiryOutcome(outcome)
        return next((p for p in self.parts if p.outcome is outcome), None)


@dataclass(frozen=True, slots=True, kw_only=True)
class ExpiryReport:
    instrument_id: str
    as_of: datetime
    expiry_completed_at: datetime | None
    final_price: FinalPrice | None
    accounts: tuple[AccountExpiry, ...]

    @property
    def complete(self) -> bool:
        """Expiry processing finished and every account flat."""
        return self.expiry_completed_at is not None and all(a.is_flat for a in self.accounts)

    def account(self, account_id) -> AccountExpiry:
        for entry in self.accounts:
            if entry.account_id == str(account_id):
                return entry
        raise FuturesValidationError(f"No expiry record for account {account_id}")

    def contracts_by_outcome(self) -> Mapping[ExpiryOutcome, int]:
        totals: dict[ExpiryOutcome, int] = defaultdict(int)
        for entry in self.accounts:
            for part in entry.parts:
                totals[part.outcome] += part.contracts
        return dict(totals)


# ---------------------------------------------------------------------------------------------- report


def _parts(steps) -> tuple[OutcomePart, ...]:
    grouped: dict[ExpiryOutcome, dict] = {}
    for step in steps:
        long_closed, short_closed = max(-step.long_change, 0), max(-step.short_change, 0)
        if not (long_closed or short_closed):
            continue
        event: PositionEvent = step.event
        if event.kind is PositionEventKind.TRANSFER_OUT:
            continue
        outcome = _BY_KIND.get(event.kind)
        if outcome is None:
            raise FuturesValidationError(f"Event {event.event_id} ({event.kind.value}) cannot close contracts")
        entry = grouped.setdefault(outcome, {"long": 0, "short": 0, "events": [], "obligations": [], "related": [],
                                             "prices": []})
        entry["long"] += long_closed
        entry["short"] += short_closed
        entry["events"].append(event.event_id)
        entry["obligations"].extend(event.obligation_ids)
        if event.related is not None and event.related not in entry["related"]:
            entry["related"].append(event.related)
        if event.price is not None and event.price not in entry["prices"]:
            entry["prices"].append(event.price)
    order = list(ExpiryOutcome)
    return tuple(OutcomePart(outcome=o, long_closed=e["long"], short_closed=e["short"], event_ids=tuple(e["events"]),
                             obligation_ids=tuple(e["obligations"]), related=tuple(e["related"]),
                             prices=tuple(e["prices"]))
                 for o, e in sorted(grouped.items(), key=lambda item: order.index(item[0])))


def _transfers(steps) -> tuple[OutcomePart, ...]:
    return tuple(OutcomePart(outcome=ExpiryOutcome.CLOSED_BEFORE_EXPIRY, long_closed=max(-s.long_change, 0),
                             short_closed=max(-s.short_change, 0), event_ids=(s.event.event_id,),
                             prices=() if s.event.price is None else (s.event.price,))
                 for s in steps if s.event.kind is PositionEventKind.TRANSFER_OUT)


def _final_life(steps) -> tuple:
    """The steps since the account was last flat before its latest step."""
    start = 0
    for index, step in enumerate(steps[:-1]):
        if not step.long_after and not step.short_after:
            start = index + 1
    return tuple(steps[start:])


def _final_variation(chain: SettlementChain | None, held: bool):
    if not held:
        return None, FinalVariationStatus.NOT_APPLICABLE, ()
    if chain is None:
        return None, FinalVariationStatus.NOT_SUPPLIED, ()
    finals = [p for p in chain.periods if p.session.final]
    if not finals:
        return None, FinalVariationStatus.UNRESOLVED, (f"Chain {chain.chain_id} has no final session",)
    period = finals[-1]
    if period.status is not PeriodStatus.SETTLED:
        return None, FinalVariationStatus.UNRESOLVED, (
            f"Final period {period.period_id} is {period.status.value}; its variation is not yet known",)
    return period.variation, FinalVariationStatus.SETTLED, ()


def expiry_report(ledger: PositionLedger, instrument: FuturesInstrument, *, as_of: datetime,
                  final: FinalPrice | None = None, chains: Mapping[str, SettlementChain] | None = None,
                  known_at: datetime | None = None) -> ExpiryReport:
    """Each account's expiry outcome at ``as_of``.

    ``final`` is the final price record (a delivery settlement price adds
    invoice amounts for delivered contracts). ``chains`` maps account ids
    to their settlement chains, from which the final variation is read.
    """
    if not isinstance(ledger, PositionLedger) or not isinstance(instrument, FuturesInstrument):
        raise FuturesValidationError("Expected a PositionLedger and a FuturesInstrument")
    if final is not None and final.instrument_id != str(instrument.instrument_id):
        raise FuturesValidationError(f"The final price is for {final.instrument_id}, not {instrument.instrument_id}")
    chains = {str(k): v for k, v in (chains or {}).items()}
    for account, chain in chains.items():
        if chain.instrument.instrument_id != instrument.instrument_id or chain.account_id != account:
            raise FuturesValidationError(f"Chain {chain.chain_id} is not account {account} in {instrument.instrument_id}")
    known_at = known_at or as_of
    accounts = []
    for account in ledger.accounts_in(instrument.instrument_id):
        steps = ledger.replay(account, instrument.instrument_id, as_of=as_of, known_at=known_at)
        parts = _parts(_final_life(steps))
        held = any(p.outcome in _AT_EXPIRY for p in parts)
        last = steps[-1] if steps else None
        long_left, short_left = (last.long_after, last.short_after) if last else (0, 0)
        held = held or bool(long_left or short_left)
        variation, status, notes = _final_variation(chains.get(str(account)), held)
        diagnostics = list(notes)
        invoices = []
        delivered = next((p for p in parts if p.outcome is ExpiryOutcome.DELIVERED), None)
        if delivered is not None:
            if final is not None and final.kind is FinalPriceKind.PHYSICAL_DELIVERY and final.is_final:
                for side, size in (("long", delivered.long_closed), ("short", delivered.short_closed)):
                    if size:
                        invoices.append((side, delivery_invoice_amount(instrument, size, final)))
            else:
                diagnostics.append("Delivered contracts await a final delivery settlement price for invoicing")
        if long_left or short_left:
            diagnostics.append(f"{long_left} long and {short_left} short contracts are still open")
        accounts.append(AccountExpiry(
            account_id=str(account), instrument_id=str(instrument.instrument_id), parts=parts, held_into_expiry=held,
            final_variation=variation, final_variation_status=status, invoices=tuple(invoices),
            remaining_long=long_left, remaining_short=short_left, transferred_out=_transfers(steps),
            lifetime=_parts(steps), diagnostics=tuple(diagnostics)))
    done = ledger.expiry_completed(instrument.instrument_id, as_of)
    return ExpiryReport(instrument_id=str(instrument.instrument_id), as_of=as_of,
                        expiry_completed_at=done.completed_at if done is not None else None, final_price=final,
                        accounts=tuple(accounts))


# --------------------------------------------------------------------------------------------- actions


def _settles_in_cash(instrument) -> bool:
    terms = instrument.settlement_terms
    style = terms.elective_default if terms.final_settlement is FinalSettlementStyle.ELECTIVE \
        else terms.final_settlement
    return style is FinalSettlementStyle.CASH


def settle_cash_expiry(ledger: PositionLedger, instrument: FuturesInstrument, final: FinalPrice, *, at: datetime,
                       recorded_at: datetime | None = None, complete: bool = True) -> PositionLedger:
    """Close every remaining contract at the final settlement price, then complete expiry.

    An estimate (such as a partial average) is refused: only a final price
    can trigger final settlement.
    """
    if not isinstance(final, FinalPrice):
        raise InvalidFuturesPriceError("Cash expiry needs a FinalPrice record")
    if final.instrument_id != str(instrument.instrument_id):
        raise InvalidFuturesPriceError(f"The final price is for {final.instrument_id}, not {instrument.instrument_id}")
    if not final.is_final or final.price is None:
        raise InvalidFuturesPriceError(f"{instrument.instrument_id}: the final price is an estimate; "
                                       "final settlement waits for the final value")
    if final.received_at > (recorded_at or at):
        raise InvalidFuturesPriceError("The final price was not yet received when expiry was processed")
    if not _settles_in_cash(instrument):
        raise FuturesValidationError(f"{instrument.instrument_id} settles physically; contracts leave by assignment")
    ledger = ledger.process_cash_expiry(instrument, price=final.price, at=at, recorded_at=recorded_at)
    return ledger.complete_expiry(instrument, at=recorded_at or at) if complete else ledger


def terminate_early(ledger: PositionLedger, instrument: FuturesInstrument, *, price, at: datetime, reason: str,
                    price_source: str, authorised_by: str, recorded_at: datetime | None = None,
                    prefix: str = "TERM", complete: bool = True) -> PositionLedger:
    """Close every holding before normal expiry at a supplied price.

    The price, its source, the reason and the authority are all required;
    nothing here decides that a termination is warranted.
    """
    for name, value in (("reason", reason), ("price_source", price_source), ("authorised_by", authorised_by)):
        if not isinstance(value, str) or not value.strip():
            raise FuturesValidationError(f"An early termination states its {name}")
    price = exact_decimal(price, "price")
    if at.utcoffset() is None:
        raise FuturesValidationError("at must be timezone-aware")
    last = instrument.last_trading_date
    if last is not None and at.date() > last:
        raise FuturesValidationError(f"{instrument.instrument_id} stopped trading on {last}; "
                                     "a termination after that is not early — settle it through final settlement")
    note = f"{reason} (price from {price_source}, authorised by {authorised_by})"
    events = []
    for holding in ledger.open_holdings(instrument, at):
        for size, side in ((holding.long_contracts, "L"), (holding.short_contracts, "S")):
            if size:
                events.append(PositionEvent(
                    event_id=f"{prefix}:{instrument.instrument_id}:{holding.account_id}:{side}",
                    kind=PositionEventKind.EARLY_TERMINATION, account_id=holding.account_id, instrument=instrument,
                    occurred_at=at, recorded_at=recorded_at or at, contracts=-size if side == "L" else size,
                    effect=ledger._effect(holding.account_id, "close"), price=price, note=note))
    if events:
        ledger = ledger.append(*events)
    if complete:
        ledger = ledger.complete_expiry(instrument, at=recorded_at or at)
    return ledger


def require_flat(report: ExpiryReport) -> None:
    """Raise if any account still holds contracts once expiry is reported complete."""
    open_ = [a for a in report.accounts if not a.is_flat]
    if open_:
        raise FuturesHoldingError(", ".join(f"{a.account_id}: {a.remaining_long} long, {a.remaining_short} short"
                                            for a in open_))
