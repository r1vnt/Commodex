"""Average-price futures: the final price is averaged over a stated period.

The averaging window comes from the final price terms; a product may leave it
out, and each listed maturity then averages over its own period. A contract
averaging another future (typically the front-month settlement price of a
benchmark) stores the exact contract used on every fixing day, built once from
the listed chain by :func:`front_month_fixings`. The schedule is part of the
contract: it does not follow the chain afterwards.

:meth:`AveragePriceRules.average` returns the running average of the fixings
supplied so far; it is the final price only once every fixing is known.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from typing import ClassVar

from ....core.calendar.business_days import business_date_range
from ..base import FuturesProduct
from ..enums import ContractVariant, FinalPriceSource, FinalSettlementStyle, PinnedPrice
from ..exceptions import (
    FuturesValidationError,
    InvalidFuturesContractError,
    InvalidFuturesPriceError,
)
from ..identifiers import ProductId
from ..references import PinnedFuturesReference
from ..terms import ContractVariantTerms, FinalPriceTerms, FuturesSettlementTerms
from ..types import exact_decimal

__all__ = ["AveragePriceRules", "AverageResult", "AveragingFixing", "average_price_product", "front_month_fixings"]

_ROUNDING = {"half_up": ROUND_HALF_UP, "half_even": ROUND_HALF_EVEN}


@dataclass(frozen=True, slots=True, kw_only=True)
class AveragingFixing:
    """One fixing day, and the exact contract whose settlement price is used that day (if a future)."""

    day: date
    future: PinnedFuturesReference | None = None

    def __post_init__(self):
        if type(self.day) is not date:
            raise FuturesValidationError("A fixing day is a date")
        if self.future is not None and not isinstance(self.future, PinnedFuturesReference):
            raise FuturesValidationError("A fixing's future is a PinnedFuturesReference")


@dataclass(frozen=True, slots=True, kw_only=True)
class AverageResult:
    """The average of the fixings known so far.

    ``value`` is the average of the observed fixings (rounded only when
    complete). ``complete`` is True once every fixing is observed; until then
    the value is a running partial average and :attr:`final_price` refuses it.
    """

    value: Decimal | None
    observed: int
    expected: int
    missing: tuple[date, ...]

    @property
    def complete(self) -> bool:
        return not self.missing and self.expected > 0

    @property
    def final_price(self) -> Decimal:
        if not self.complete:
            raise InvalidFuturesPriceError(
                f"{len(self.missing)} of {self.expected} fixings are missing; a partial average is not final")
        return self.value


@dataclass(frozen=True, slots=True, kw_only=True)
class AveragePriceRules(ContractVariantTerms):
    """Averaging rules of an average-price contract.

    ``reference_product`` averages another future's daily settlement price,
    with the contract used each day pinned in ``fixings`` (required on every
    listed maturity). Without it, the contract averages the final price
    terms' observable, on the explicit ``fixings`` days or else on every
    business day of the window. ``precision`` rounds the final average to
    that many decimal places (``rounding`` is ``half_up`` or ``half_even``).
    """

    variant: ClassVar[ContractVariant] = ContractVariant.AVERAGE_PRICE
    excludes: ClassVar[frozenset[ContractVariant]] = frozenset({ContractVariant.PHYSICAL})

    reference_product: ProductId | None = None
    fixings: tuple[AveragingFixing, ...] = ()
    precision: int | None = None
    rounding: str = "half_up"

    def __post_init__(self):
        if self.reference_product is not None:
            object.__setattr__(self, "reference_product", ProductId(self.reference_product))
        fixings = tuple(self.fixings)
        if not all(isinstance(f, AveragingFixing) for f in fixings):
            raise FuturesValidationError("fixings are AveragingFixing records")
        days = [f.day for f in fixings]
        if days != sorted(set(days)):
            raise FuturesValidationError("Fixing days are in order and each appears once")
        object.__setattr__(self, "fixings", fixings)
        if self.precision is not None and (type(self.precision) is not int or self.precision < 0):
            raise FuturesValidationError("precision is a non-negative number of decimal places")
        if self.rounding not in _ROUNDING:
            raise FuturesValidationError(f"rounding is one of {', '.join(_ROUNDING)}")
        for fixing in fixings:
            if (fixing.future is None) != (self.reference_product is None):
                raise FuturesValidationError(
                    "Fixings name a pinned future exactly when the contract averages a reference product")
            if fixing.future is not None:
                if fixing.future.product_id != self.reference_product:
                    raise FuturesValidationError(
                        f"A fixing pins {fixing.future.product_id}, not {self.reference_product}")
                if fixing.future.price is not PinnedPrice.DAILY_SETTLEMENT:
                    raise FuturesValidationError("An averaged future contributes its daily settlement price")

    def check_product(self, product) -> None:
        _check_average(product.settlement_terms)
        if self.fixings:
            raise InvalidFuturesContractError("Fixing days belong to each listed maturity, not to the product")

    def check(self, instrument) -> None:
        final = _check_average(instrument.settlement_terms)
        if self.reference_product is not None and not self.fixings:
            raise InvalidFuturesContractError(
                f"{instrument.instrument_id} averages {self.reference_product}: pin the contract for each fixing day "
                "(front_month_fixings builds the schedule from the listed chain)")
        outside = [f.day for f in self.fixings if not final.window_start <= f.day <= final.window_end]
        if outside:
            raise InvalidFuturesContractError(f"Fixing day {outside[0]} is outside the averaging window")
        settle = instrument.final_settlement_date
        if settle is not None and settle < final.window_end:
            raise InvalidFuturesContractError("Final settlement cannot come before the averaging window ends")

    def fixing_days(self, instrument, calendar=None) -> tuple[date, ...]:
        """The fixing days: the explicit schedule, or every business day of the window."""
        if self.fixings:
            return tuple(f.day for f in self.fixings)
        final = instrument.settlement_terms.final_price
        return tuple(business_date_range(final.window_start, final.window_end, calendar, include_end=True))

    def average(self, instrument, prices: Mapping[date, object], calendar=None) -> AverageResult:
        """The average of ``prices`` (fixing day → price) over the fixing days.

        Prices for days that are not fixing days are refused, so a stray
        observation cannot enter the average. Missing days stay missing.
        """
        days = self.fixing_days(instrument, calendar)
        expected = set(days)
        stray = sorted(d for d in prices if d not in expected)
        if stray:
            raise FuturesValidationError(f"{stray[0]} is not a fixing day of {instrument.instrument_id}")
        observed = [exact_decimal(prices[d], f"price on {d}") for d in days if d in prices]
        missing = tuple(d for d in days if d not in prices)
        if not observed:
            return AverageResult(value=None, observed=0, expected=len(days), missing=missing)
        value = sum(observed, Decimal(0)) / len(observed)
        if not missing and self.precision is not None:
            value = value.quantize(Decimal(1).scaleb(-self.precision), rounding=_ROUNDING[self.rounding])
        return AverageResult(value=value, observed=len(observed), expected=len(days), missing=missing)


def _check_average(settlement: FuturesSettlementTerms) -> FinalPriceTerms:
    if settlement.final_settlement is not FinalSettlementStyle.CASH:
        raise InvalidFuturesContractError("An average-price contract is cash settled")
    if settlement.final_price.source is not FinalPriceSource.PERIOD_AVERAGE:
        raise InvalidFuturesContractError("An average-price contract has a period-average final price")
    return settlement.final_price


def front_month_fixings(days: Sequence[date], chain: Sequence, *, roll_before_expiry: int = 0
                        ) -> tuple[AveragingFixing, ...]:
    """Pin, for each fixing day, the contract at the front of ``chain`` on that day.

    ``chain`` holds the listed contracts of one product. A contract is the
    front month up to its last trading day; with ``roll_before_expiry`` = n it
    stops being used n fixing days earlier (counted among ``days``, so a
    contract expiring after the window is used to the window's end). The result is a fixed schedule:
    later listings or rolls do not change it.
    """
    days = tuple(days)
    if not days or list(days) != sorted(set(days)):
        raise FuturesValidationError("Fixing days are a non-empty ordered list without repeats")
    if type(roll_before_expiry) is not int or roll_before_expiry < 0:
        raise FuturesValidationError("roll_before_expiry is a non-negative number of fixing days")
    contracts = sorted(chain, key=lambda c: (c.maturity.start, c.maturity.end))
    if len({c.product_id for c in contracts}) > 1:
        raise FuturesValidationError("A front-month chain holds contracts of one product")
    cutoffs = []
    for contract in contracts:
        last = contract.last_trading_date
        if last is None:
            raise FuturesValidationError(f"{contract.instrument_id} has no last trading day")
        if last > days[-1]:  # expires after the window: any roll falls outside it
            cutoffs.append(days[-1])
            continue
        eligible = [i for i, d in enumerate(days) if d <= last]
        cutoffs.append(days[eligible[-1] - roll_before_expiry] if eligible
                       and eligible[-1] >= roll_before_expiry else None)
    fixings = []
    for day in days:
        front = next((c for c, cut in zip(contracts, cutoffs, strict=True) if cut is not None and day <= cut), None)
        if front is None:
            raise FuturesValidationError(f"No contract in the chain is the front month on {day}")
        fixings.append(AveragingFixing(day=day, future=PinnedFuturesReference.to(
            front, price=PinnedPrice.DAILY_SETTLEMENT)))
    return tuple(fixings)


def average_price_product(*, product_id, specification, commodity, market_reference, economics,
                          observable_id: str | None = None, reference_product: ProductId | str | None = None,
                          precision: int | None = None, rounding: str = "half_up",
                          settlement_options: dict | None = None, extra_variants=(), **product_terms
                          ) -> FuturesProduct:
    """A cash-settled average-price product averaging over each maturity's period.

    Give ``observable_id`` to average an index, or ``reference_product`` to
    average another future (each listed maturity then needs its pinned
    fixing schedule).
    """
    if (observable_id is None) == (reference_product is None):
        raise FuturesValidationError("Average either an observable or a reference product")
    final_price = FinalPriceTerms(source=FinalPriceSource.PERIOD_AVERAGE,
                                  observable_id=observable_id or f"{reference_product}:daily_settlement")
    settlement = FuturesSettlementTerms(final_settlement=FinalSettlementStyle.CASH, final_price=final_price,
                                        **(settlement_options or {}))
    rules = AveragePriceRules(reference_product=reference_product, precision=precision, rounding=rounding)
    return FuturesProduct(product_id=product_id, specification=specification, commodity=commodity,
                          market_reference=market_reference, economics=economics, settlement_terms=settlement,
                          variants=(rules, *extra_variants), **product_terms)
