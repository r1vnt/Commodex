"""Averaging fixings over a pricing period, keeping the known and unknown parts apart.

The period price is the weighted average

    S = sum(w_j x S_j) / sum(w_j)

with weights that are equal, or based on volume, calendar days or delivery
hours. The arithmetic is done by the Core averaging functions
(:func:`~commodex.core.conventions.settlement.averaging.calculate_settlement_average`).

During the period only some fixings are known. With equal weights and m of
n fixings known,

    S = (m / n) x S_known + ((n - m) / n) x S_remaining

so if 12 of 20 fixings average $72.00, 60% of the period is fixed. A running
average is information: :class:`PartialAverage` refuses to be used as a
settlement price until every fixing is known.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType

from ....core.conventions.settlement.averaging import (
    AveragingMethod,
    AveragingObservation,
    calculate_settlement_average,
)
from ..enums import RoundingPoint
from ..exceptions import InvalidSwapPriceRuleError, PartialAverageError
from .rounding import RoundingStep, round_at

__all__ = [
    "PartialAverage",
    "WeightBasis",
    "averaging_method",
    "day_weights",
    "split_average",
    "weighted_average",
]


class WeightBasis(StrEnum):
    """What each fixing's weight in the average is."""

    EQUAL = "equal"
    VOLUME = "volume"  # a traded or delivered volume per fixing day
    DAYS = "days"  # calendar days each fixing stands for, up to the next fixing
    HOURS = "hours"  # delivery hours each fixing stands for


_METHODS = {WeightBasis.EQUAL: AveragingMethod.ARITHMETIC_MEAN,
            WeightBasis.VOLUME: AveragingMethod.VOLUME_WEIGHTED_MEAN,
            WeightBasis.DAYS: AveragingMethod.TIME_WEIGHTED_MEAN,
            WeightBasis.HOURS: AveragingMethod.DELIVERY_HOUR_WEIGHTED_MEAN}
_FIELDS = {WeightBasis.VOLUME: "volume", WeightBasis.DAYS: "duration", WeightBasis.HOURS: "delivery_hours"}


def averaging_method(basis: WeightBasis | str) -> AveragingMethod:
    """The Core averaging method for a weight basis."""
    return _METHODS[WeightBasis(basis)]


def day_weights(days: Sequence[date], window_end: date) -> dict[date, Decimal]:
    """Calendar days each fixing day stands for: up to the next fixing day, the last up to ``window_end``.

    A Friday fixing followed by a Monday fixing stands for three days.
    """
    days = tuple(days)
    if list(days) != sorted(set(days)):
        raise InvalidSwapPriceRuleError("Fixing days are ordered without repeats")
    if days and window_end < days[-1]:
        raise InvalidSwapPriceRuleError("The window ends before its last fixing day")
    following = (*days[1:], window_end + timedelta(days=1))
    return {d: Decimal((n - d).days) for d, n in zip(days, following, strict=True)}


def _weights_for(basis: WeightBasis, expected: tuple[date, ...], weights: Mapping[date, Decimal] | None,
                 window_end: date | None) -> Mapping[date, Decimal]:
    if basis is WeightBasis.EQUAL:
        if weights:
            raise InvalidSwapPriceRuleError("Equal weighting takes no weights")
        return {d: Decimal(1) for d in expected}
    if basis is WeightBasis.DAYS and weights is None:
        if window_end is None:
            raise InvalidSwapPriceRuleError("Day weighting needs the window's end date")
        return day_weights(expected, window_end)
    out = {}
    for d, w in (weights or {}).items():
        if isinstance(w, (bool, float)):
            raise InvalidSwapPriceRuleError(f"Weight on {d} must be exact")
        w = w if isinstance(w, Decimal) else Decimal(str(w))
        if w < 0:
            raise InvalidSwapPriceRuleError(f"Weight on {d} is negative")
        out[d] = w
    return out


def weighted_average(fixings: Mapping[date, Decimal], *, basis: WeightBasis | str = WeightBasis.EQUAL,
                     weights: Mapping[date, Decimal] | None = None, window_end: date | None = None,
                     rounding: Sequence[RoundingStep] = ()) -> Decimal:
    """The weighted average of ``fixings``, rounding each fixing and the average where the contract says."""
    basis = WeightBasis(basis)
    days = tuple(sorted(fixings))
    if not days:
        raise InvalidSwapPriceRuleError("An average needs at least one fixing")
    weight_of = _weights_for(basis, days, weights, window_end)
    missing = [d for d in days if d not in weight_of]
    if missing:
        raise InvalidSwapPriceRuleError(f"No {basis.value} weight for {missing[0]}")
    observations = []
    for d in days:
        extra = {} if basis is WeightBasis.EQUAL else {_FIELDS[basis]: weight_of[d]}
        observations.append(AveragingObservation(price=round_at(RoundingPoint.FIXING, fixings[d], rounding),
                                                 observation_date=d, **extra))
    price = calculate_settlement_average(averaging_method(basis), observations).price
    return round_at(RoundingPoint.AVERAGE, price, rounding)


@dataclass(frozen=True, slots=True, kw_only=True)
class PartialAverage:
    """A period's average as known so far: the known part, the remaining part and how much is fixed.

    ``fixed_fraction`` is the share of the period's total weight already
    fixed: m/n for equal weights, and the known weight over the total weight
    otherwise. It is None when the remaining weights are not yet known (a
    volume-weighted average before the remaining volumes are reported).
    """

    basis: WeightBasis
    expected: tuple[date, ...]
    known: tuple[date, ...]
    known_average: Decimal | None
    known_weight: Decimal
    total_weight: Decimal | None
    weights: Mapping[date, Decimal] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "weights", MappingProxyType(dict(self.weights)))

    @property
    def missing(self) -> tuple[date, ...]:
        known = set(self.known)
        return tuple(d for d in self.expected if d not in known)

    @property
    def m(self) -> int:
        return len(self.known)

    @property
    def n(self) -> int:
        return len(self.expected)

    @property
    def final(self) -> bool:
        """True only when every expected fixing is known."""
        return bool(self.expected) and not self.missing

    @property
    def fixed_fraction(self) -> Decimal | None:
        if self.total_weight is None:
            return None
        if self.total_weight == 0:
            return Decimal(0)
        return self.known_weight / self.total_weight

    @property
    def settlement_price(self) -> Decimal:
        """The final average. Refused while any fixing is unknown."""
        if not self.final:
            raise PartialAverageError(
                f"{self.m} of {self.n} fixings are known; a running average is not a settlement price")
        return self.known_average

    def implied_average(self, remaining_average: Decimal) -> Decimal:
        """The period average if the remaining fixings average ``remaining_average``.

        For equal weights this is ``m/n x known + (n-m)/n x remaining``. For
        other weights the remaining weights must already be known. The result
        is an estimate, never a settlement price.
        """
        if self.known_average is None:
            return remaining_average
        fraction = self.fixed_fraction
        if fraction is None:
            raise InvalidSwapPriceRuleError("The remaining weights are not known, so the average cannot be implied")
        return fraction * self.known_average + (1 - fraction) * remaining_average


def split_average(expected: Sequence[date], fixings: Mapping[date, Decimal], *,
                  basis: WeightBasis | str = WeightBasis.EQUAL, weights: Mapping[date, Decimal] | None = None,
                  window_end: date | None = None, rounding: Sequence[RoundingStep] = ()) -> PartialAverage:
    """The known part of a period average over ``expected`` fixing days.

    Fixings on days that are not expected are ignored. For volume weights,
    a known fixing needs its volume; the total weight is known only when every
    expected day's volume is given.
    """
    basis = WeightBasis(basis)
    expected = tuple(expected)
    if list(expected) != sorted(set(expected)):
        raise InvalidSwapPriceRuleError("Expected fixing days are ordered without repeats")
    weight_of = _weights_for(basis, expected, weights, window_end or (expected[-1] if expected else None))
    known = tuple(d for d in expected if d in fixings and d in weight_of)
    average = (weighted_average({d: fixings[d] for d in known}, basis=basis,
                                weights=None if basis is WeightBasis.EQUAL else {d: weight_of[d] for d in known},
                                rounding=rounding)
               if known else None)
    known_weight = sum((weight_of[d] for d in known), Decimal(0))
    total = sum((weight_of[d] for d in expected), Decimal(0)) if all(d in weight_of for d in expected) else None
    return PartialAverage(basis=basis, expected=expected, known=known, known_average=average,
                          known_weight=known_weight, total_weight=total,
                          weights={d: weight_of[d] for d in expected if d in weight_of})
