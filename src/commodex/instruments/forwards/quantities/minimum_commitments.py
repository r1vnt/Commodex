"""Minimum quantity commitments: at least an agreed quantity per month, year or other period.

Evaluation only measures delivered (or taken) quantity against the
commitment and reports the shortfall. What a shortfall costs (take-or-pay,
make-up rights, deficiency payments) belongs to the flexibility terms.
Periods with no delivery data are reported as pending, not as a full
shortfall.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from .fixed import QuantityAmount
from .flow_based import IntervalQuantity

__all__ = [
    "CommitmentResult",
    "MinimumCommitment",
    "evaluate_commitment",
    "evaluate_commitments",
    "monthly_commitments",
]


@dataclass(frozen=True, slots=True)
class MinimumCommitment:
    """At least ``minimum`` over ``[start, end)`` (dates, end exclusive)."""

    commitment_id: str
    start: date
    end: date
    minimum: QuantityAmount

    def __post_init__(self):
        object.__setattr__(self, "commitment_id", _text(self.commitment_id, "commitment_id"))
        if not isinstance(self.start, date) or not isinstance(self.end, date) or self.end <= self.start:
            raise ForwardValidationError("A commitment period needs dates with end after start")
        if not isinstance(self.minimum, QuantityAmount) or self.minimum.magnitude < 0:
            raise ForwardValidationError("A minimum commitment must be a non-negative QuantityAmount")

    def covers(self, day: date) -> bool:
        return self.start <= day < self.end


@dataclass(frozen=True, slots=True)
class CommitmentResult:
    commitment: MinimumCommitment
    delivered: QuantityAmount | None
    complete: bool

    @property
    def shortfall(self) -> QuantityAmount | None:
        """The quantity below the minimum; ``None`` while data is missing and the period is open."""
        if self.delivered is None:
            return None
        gap = self.commitment.minimum - self.delivered
        return gap if gap.magnitude > 0 else QuantityAmount.zero(gap.unit)

    @property
    def excess(self) -> QuantityAmount | None:
        if self.delivered is None:
            return None
        over = self.delivered - self.commitment.minimum
        return over if over.magnitude > 0 else QuantityAmount.zero(over.unit)

    @property
    def met(self) -> bool | None:
        """True or False once decidable; ``None`` while it can still be met."""
        if self.delivered is not None and self.delivered.exact >= self.commitment.minimum.exact:
            return True
        if not self.complete:
            return None
        return False


def _deliveries(deliveries) -> list[tuple[date, QuantityAmount]]:
    items = []
    for item in deliveries:
        if isinstance(item, IntervalQuantity):
            day = item.delivery_date or item.interval.start.value.date()
            items.append((day, item.amount))
        else:
            day, amount = item
            if not isinstance(day, date) or not isinstance(amount, QuantityAmount):
                raise ForwardValidationError("Deliveries are (date, QuantityAmount) pairs or IntervalQuantity records")
            items.append((day, amount))
    return items


def evaluate_commitment(commitment: MinimumCommitment, deliveries: Iterable, *,
                        complete: bool = True) -> CommitmentResult:
    """Delivered quantity inside the commitment period against its minimum.

    ``complete=False`` marks the period as still open, so a shortfall so far
    is not yet a failure (``met`` is ``None``).
    """
    delivered = None
    for day, amount in _deliveries(deliveries):
        if commitment.covers(day):
            delivered = amount if delivered is None else delivered + amount
    if delivered is None and complete:
        delivered = QuantityAmount.zero(commitment.minimum.unit)
    elif delivered is not None:
        commitment.minimum.compatible(delivered)
    return CommitmentResult(commitment, delivered, complete)


def evaluate_commitments(commitments: Iterable[MinimumCommitment], deliveries: Iterable, *,
                         as_of: date) -> tuple[CommitmentResult, ...]:
    """Evaluate every commitment; a period is complete once ``as_of`` reaches its end."""
    items = _deliveries(deliveries)
    return tuple(evaluate_commitment(c, items, complete=as_of >= c.end) for c in commitments)


def monthly_commitments(year: int, minimum: QuantityAmount, *, months: Iterable[int] = range(1, 13),
                        prefix: str = "MIN") -> tuple[MinimumCommitment, ...]:
    """The same minimum for each listed month of ``year``."""
    result = []
    for month in months:
        end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
        result.append(MinimumCommitment(f"{prefix}-{year:04d}-{month:02d}", date(year, month, 1), end, minimum))
    return tuple(result)
