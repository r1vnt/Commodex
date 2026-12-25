"""Futures validation that tells four kinds of problem apart.

=================== ======================================================
``invalid_terms``   the contract, trade or record itself is wrong
``missing_data``    something needed has not been supplied (not an error in
                    the contract: a future awaiting its final price is valid)
``unresolved``      a future event has not happened yet
``conflicting``     two supplied records disagree
=================== ======================================================

Each check returns findings in one of the section 23.1 categories
(identity, dates, quantity, price, position, settlement, delivery,
continuous); ``ValidationReport.raise_for_errors`` raises the matching
specific exception for the first invalid or conflicting finding. Nothing
here corrects a record.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from .base import FuturesHolding, FuturesInstrument, FuturesTrade
from .exceptions import (
    AssignmentMismatchError,
    BrokenSettlementChainError,
    FuturesValidationError,
    InvalidFuturesContractError,
    InvalidFuturesMaturityError,
    InvalidFuturesQuantityError,
    InvalidSeriesAdjustmentError,
    InvalidSettlementCorrectionError,
    InvalidTenderError,
    InvalidTickError,
    OpenHoldingAfterExpiryError,
)
from .expiry.dates import contract_dates

__all__ = [
    "Finding",
    "FindingKind",
    "ValidationCategory",
    "ValidationReport",
    "validate_chain",
    "validate_contract",
    "validate_ledger",
    "validate_series",
    "validate_settlement_prices",
    "validate_tenders",
    "validate_trade",
]


class FindingKind(StrEnum):
    INVALID_TERMS = "invalid_terms"
    MISSING_DATA = "missing_data"
    UNRESOLVED = "unresolved"
    CONFLICTING = "conflicting"


class ValidationCategory(StrEnum):
    IDENTITY = "identity"
    DATES = "dates"
    QUANTITY = "quantity"
    PRICE = "price"
    POSITION = "position"
    SETTLEMENT = "settlement"
    DELIVERY = "delivery"
    CONTINUOUS = "continuous"


_ERRORS = {
    ValidationCategory.IDENTITY: InvalidFuturesContractError,
    ValidationCategory.DATES: InvalidFuturesMaturityError,
    ValidationCategory.QUANTITY: InvalidFuturesQuantityError,
    ValidationCategory.PRICE: InvalidTickError,
    ValidationCategory.POSITION: OpenHoldingAfterExpiryError,
    ValidationCategory.SETTLEMENT: BrokenSettlementChainError,
    ValidationCategory.DELIVERY: InvalidTenderError,
    ValidationCategory.CONTINUOUS: InvalidSeriesAdjustmentError,
}


@dataclass(frozen=True, slots=True, kw_only=True)
class Finding:
    category: ValidationCategory
    kind: FindingKind
    subject: str
    message: str
    error: type[Exception] | None = None  # the specific exception for this finding, when one fits


@dataclass(frozen=True, slots=True)
class ValidationReport:
    findings: tuple[Finding, ...] = ()

    def __add__(self, other: ValidationReport) -> ValidationReport:
        return ValidationReport((*self.findings, *other.findings))

    def of(self, kind: FindingKind | str) -> tuple[Finding, ...]:
        kind = FindingKind(kind)
        return tuple(f for f in self.findings if f.kind is kind)

    @property
    def valid(self) -> bool:
        """No invalid terms and no conflicting records; missing data and pending events are allowed."""
        return not self.of(FindingKind.INVALID_TERMS) and not self.of(FindingKind.CONFLICTING)

    @property
    def complete(self) -> bool:
        """Valid, with nothing missing and nothing still to happen."""
        return not self.findings

    def raise_for_errors(self) -> None:
        for finding in self.findings:
            if finding.kind in (FindingKind.INVALID_TERMS, FindingKind.CONFLICTING):
                raise (finding.error or _ERRORS[finding.category])(f"{finding.subject}: {finding.message}")


def _f(category, kind, subject, message, error=None) -> Finding:
    return Finding(category=ValidationCategory(category), kind=FindingKind(kind), subject=str(subject),
                   message=message, error=error)


# --------------------------------------------------------------------------------------------- contract


def validate_contract(instrument: FuturesInstrument, *, on=None) -> ValidationReport:
    """Identity and dates. Date order is checked only where the contract's own dates define one."""
    iid = str(instrument.instrument_id)
    findings = []
    reference = instrument.lifecycle.contract
    if reference.product_id != str(instrument.product_id):
        findings.append(_f("identity", "conflicting", iid, f"the lifecycle is for product {reference.product_id}, "
                           f"the contract for {instrument.product_id}"))
    if reference.contract_id not in (iid, f"{instrument.product_id}-{instrument.maturity.name}"):
        findings.append(_f("identity", "conflicting", iid, f"the lifecycle names contract {reference.contract_id}"))
    venue = str(instrument.market_reference.venue_id) if getattr(instrument.market_reference, "venue_id", None) else None
    if venue and reference.venue_id and reference.venue_id != venue:
        findings.append(_f("identity", "conflicting", iid, f"the lifecycle is for venue {reference.venue_id}, "
                           f"the contract for {venue}"))
    if instrument.specification.version is None:
        findings.append(_f("identity", "missing_data", iid, "the specification reference has no version"))
    dates = contract_dates(instrument, strict=False)
    for issue in dates.issues():
        findings.append(_f("dates", "invalid_terms", iid, issue.message))
    if dates.last_trade is None:
        findings.append(_f("dates", "missing_data", iid, "no last trading day"))
    if instrument.settlement_terms.deliverable and dates.first_notice is None and dates.first_delivery is None:
        findings.append(_f("dates", "missing_data", iid, "a deliverable contract with no notice or delivery dates"))
    if on is not None and dates.final_payment is None and dates.last_trade is not None and on > dates.last_trade:
        findings.append(_f("dates", "unresolved", iid, "trading has ended but no final payment date is known"))
    return ValidationReport(tuple(findings))


def validate_trade(trade: FuturesTrade) -> ValidationReport:
    """Whole contracts and the tick grid (unless the trade is marked off-tick)."""
    findings = []
    economics = trade.instrument.economics
    if isinstance(trade.contracts, bool) or not isinstance(trade.contracts, int) or trade.contracts <= 0:
        findings.append(_f("quantity", "invalid_terms", trade.trade_id, "a trade is a positive whole number of "
                           "contracts", InvalidFuturesQuantityError))
    if not getattr(trade, "off_tick", False) and not economics.is_on_tick(trade.price):
        findings.append(_f("price", "invalid_terms", trade.trade_id,
                           f"{trade.price} is not on the {economics.tick_size} tick grid", InvalidTickError))
    return ValidationReport(tuple(findings))


def validate_settlement_prices(instrument: FuturesInstrument, prices) -> ValidationReport:
    """Settlement prices against the settlement grid (not the trading tick), when the terms state one."""
    precision = instrument.settlement_terms.settlement_precision
    iid = str(instrument.instrument_id)
    findings = []
    records = [p for p in prices.prices if p.instrument_id == iid]
    if precision is None:
        if records:
            findings.append(_f("price", "missing_data", iid, "no settlement precision is stated; prices are not "
                               "checked against a grid"))
        return ValidationReport(tuple(findings))
    for price in records:
        if not precision.is_on_grid(price.price):
            findings.append(_f("price", "invalid_terms", f"{iid}@{price.session}v{price.version}",
                               f"{price.price} is not a multiple of {precision.increment} ({precision.source})"))
    return ValidationReport(tuple(findings))


# --------------------------------------------------------------------------------------------- holdings


def validate_ledger(ledger, instrument: FuturesInstrument, *, as_of: datetime, known_at: datetime | None = None,
                    holdings: Iterable[FuturesHolding] = ()) -> ValidationReport:
    """The ledger reproduces each supplied holding, and nothing remains once expiry processing completed."""
    iid = str(instrument.instrument_id)
    findings = []
    for holding in holdings:
        derived = ledger.holding(holding.account_id, instrument, holding.as_of, known_at=known_at)
        if (derived.long_contracts, derived.short_contracts) != (holding.long_contracts, holding.short_contracts):
            findings.append(_f("position", "conflicting", holding.holding_id,
                               f"holding shows {holding.long_contracts} long / {holding.short_contracts} short; the "
                               f"ledger gives {derived.long_contracts} / {derived.short_contracts}",
                               FuturesValidationError))
    completed = ledger.expiry_completed(instrument.instrument_id, as_of)
    if completed is not None:
        for account in ledger.accounts_in(instrument.instrument_id):
            holding = ledger.holding(account, instrument, as_of, known_at=known_at)
            if holding.long_contracts or holding.short_contracts:
                findings.append(_f("position", "invalid_terms", f"{account}:{iid}",
                                   "contracts remain after expiry processing completed", OpenHoldingAfterExpiryError))
    elif instrument.last_trading_date is not None and as_of.date() > instrument.last_trading_date:
        findings.append(_f("position", "unresolved", iid, "the contract stopped trading; expiry is not yet processed"))
    return ValidationReport(tuple(findings))


def validate_chain(chain, prices=None) -> ValidationReport:
    """An unbroken price chain, internal consistency and one payment per period and price version."""
    subject = getattr(chain, "chain_id", "chain")
    findings = []
    for period in chain.periods:
        status = period.status.value
        if status == "unresolved":
            findings.append(_f("settlement", "missing_data", period.period_id, "no settlement price"))
        elif status == "provisional":
            findings.append(_f("settlement", "unresolved", period.period_id,
                               f"waits for {period.blocked_by or 'an earlier period'}"))
    if prices is not None:
        for problem in chain.validate(prices):
            findings.append(_f("settlement", "invalid_terms", subject, problem, BrokenSettlementChainError))
    gap = chain.reconcile()
    if gap is not None and gap != 0:
        findings.append(_f("settlement", "invalid_terms", subject, f"payments differ from the expected total by {gap}",
                           BrokenSettlementChainError))
    ids = Counter(cf.cashflow_id for cf in chain.cashflows)
    for cashflow_id, count in ids.items():
        if count > 1:
            findings.append(_f("settlement", "conflicting", cashflow_id, f"paid {count} times",
                               InvalidSettlementCorrectionError))
    return ValidationReport(tuple(findings))


def validate_tenders(book, ledger, *, at: datetime) -> ValidationReport:
    """Outstanding tenders never exceed the short holding, and assignments never exceed what was tendered."""
    instrument = book.instrument
    findings = []
    for account in sorted({str(t.account_id) for t in book.tenders}):
        tendered = book.tendered_by(account, at)
        short = ledger.holding(account, instrument, at).short_contracts
        if tendered > short:
            findings.append(_f("delivery", "invalid_terms", account,
                               f"{tendered} contracts tendered against {short} short", InvalidTenderError))
    for tender in book.tenders:
        if book.assigned(tender.tender_id, at) > tender.contracts:
            findings.append(_f("delivery", "conflicting", tender.tender_id,
                               "more contracts assigned than tendered", AssignmentMismatchError))
        elif tender.submitted_at <= at and book.outstanding(tender.tender_id, at):
            findings.append(_f("delivery", "unresolved", tender.tender_id, "awaiting assignment"))
    return ValidationReport(tuple(findings))


# ------------------------------------------------------------------------------------------- continuous


def validate_series(definition, prices: Iterable = ()) -> ValidationReport:
    """A complete definition, and no non-positive price where ratio adjustment would divide by it.

    ``prices`` are the settlement prices the series would read (any records
    with a ``price``); they are only checked, not used.
    """
    findings = []
    sid = definition.series_id
    method = getattr(definition.adjustment, "value", definition.adjustment)
    weighting = getattr(definition.weighting, "value", definition.weighting)
    if weighting == "constant_maturity" and definition.target_maturity_days is None:
        findings.append(_f("continuous", "missing_data", sid, "a constant-maturity series needs a target maturity"))
    if method == "ratio":
        bad = [p for p in prices if p.price is not None and p.price <= 0]
        for price in bad:
            findings.append(_f("continuous", "invalid_terms", sid,
                               f"ratio adjustment over a non-positive price ({price.instrument_id} {price.session}: "
                               f"{price.price}); choose difference or unadjusted", InvalidSeriesAdjustmentError))
    return ValidationReport(tuple(findings))
