"""Block trades: privately negotiated trades, checked against supplied thresholds.

A block trade is agreed away from the order book and reported to the venue.
Whether it qualifies depends on the venue's published minimum size and
reporting deadline, which this module never assumes: thresholds are supplied
(or read from the shared ``BlockTradeSpecification``), each with the period it
applies to.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from ...specifications.trading.block_trades import BlockTradeSpecification
from ..base import FuturesTrade
from ..exceptions import FuturesValidationError
from ..references import PartyReference

__all__ = ["BlockCheck", "BlockThreshold", "BlockTrade", "check_block"]


@dataclass(frozen=True, slots=True, kw_only=True)
class BlockThreshold:
    """A venue's block rule for one product: minimum contracts and reporting deadline.

    ``reporting_deadline`` is the longest time from agreement to report.
    The rule applies from ``effective_from`` to ``effective_to`` (inclusive).
    """

    product_id: str
    minimum_contracts: int
    reporting_deadline: timedelta | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    source: str = ""

    def __post_init__(self):
        if type(self.minimum_contracts) is not int or self.minimum_contracts <= 0:
            raise FuturesValidationError("A block minimum is a positive whole number of contracts")
        if self.reporting_deadline is not None and (not isinstance(self.reporting_deadline, timedelta)
                                                    or self.reporting_deadline <= timedelta(0)):
            raise FuturesValidationError("A reporting deadline is a positive timedelta")

    @classmethod
    def from_specification(cls, spec: BlockTradeSpecification, *, product_id: str, **terms) -> BlockThreshold:
        """A threshold from the shared specification, whose minimum must be a whole number of contracts."""
        if not spec.eligible or spec.minimum is None:
            raise FuturesValidationError(f"{product_id} has no block trade threshold")
        if spec.minimum != spec.minimum.to_integral_value():
            raise FuturesValidationError("The specification's block minimum is not a whole number of contracts")
        return cls(product_id=product_id, minimum_contracts=int(spec.minimum), **terms)

    def applies_on(self, day: date) -> bool:
        return (self.effective_from is None or day >= self.effective_from) and \
            (self.effective_to is None or day <= self.effective_to)


@dataclass(frozen=True, slots=True, kw_only=True)
class BlockTrade:
    """A privately negotiated trade: the trade, when it was agreed and when it was reported."""

    trade: FuturesTrade
    agreed_at: datetime
    reported_at: datetime | None = None
    counterparty: PartyReference | None = None

    def __post_init__(self):
        if not isinstance(self.trade, FuturesTrade):
            raise FuturesValidationError("A block is a FuturesTrade")
        for name in ("agreed_at", "reported_at"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, datetime) or value.utcoffset() is None):
                raise FuturesValidationError(f"{name} is a timezone-aware datetime")
        if self.reported_at is not None and self.reported_at < self.agreed_at:
            raise FuturesValidationError("A block cannot be reported before it is agreed")


@dataclass(frozen=True, slots=True, kw_only=True)
class BlockCheck:
    eligible: bool
    reasons: tuple[str, ...] = ()
    threshold: BlockThreshold | None = None
    pending_report: bool = False

    def __bool__(self) -> bool:
        return self.eligible


def check_block(block: BlockTrade, thresholds: Iterable[BlockThreshold], *, as_of: datetime | None = None
                ) -> BlockCheck:
    """Whether ``block`` meets the threshold in force on its trade date.

    A block not yet reported is pending (not ineligible) until its deadline
    passes at ``as_of``. With no supplied threshold it is not eligible.
    """
    trade = block.trade
    product = str(trade.instrument.product_id)
    candidates = [t for t in thresholds if t.product_id == product and t.applies_on(trade.trade_date)]
    if len(candidates) > 1:
        raise FuturesValidationError(f"Several block thresholds apply to {product} on {trade.trade_date}")
    if not candidates:
        return BlockCheck(eligible=False, reasons=(f"no block threshold supplied for {product} on {trade.trade_date}",))
    threshold, reasons, pending = candidates[0], [], False
    if trade.contracts < threshold.minimum_contracts:
        reasons.append(f"{trade.contracts} contracts is below the block minimum of {threshold.minimum_contracts}")
    if threshold.reporting_deadline is not None:
        due = block.agreed_at + threshold.reporting_deadline
        if block.reported_at is None:
            if as_of is not None and as_of > due:
                reasons.append(f"not reported by {due.isoformat()}")
            else:
                pending = True
        elif block.reported_at > due:
            reasons.append(f"reported {block.reported_at - due} after the deadline")
    return BlockCheck(eligible=not reasons, reasons=tuple(reasons), threshold=threshold, pending_report=pending)
