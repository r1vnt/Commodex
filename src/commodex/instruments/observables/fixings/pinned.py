"""Fixings pinned to exact listed futures contracts.

Many floating prices are averages of a nearby futures contract, and the
contract changes during the pricing window when the nearby one expires. The
schedule built here names the exact contract for every fixing day, so the
price can never drift with the chain: later listings, rolls or adjusted
continuous series do not change it.

Selection rules:

* :func:`nearby_fixings`: the first, second or n-th nearby contract on each
  day. ``roll_before_expiry`` = 0 keeps the expiring contract through its
  last trading day; 1 moves to the next contract on that day; n moves n
  fixing days earlier.
* :func:`named_month_fixings`: one named contract for every day.
* :func:`custom_fixings`: a caller-supplied roll rule choosing a contract per
  day.

Contracts are read through a few attributes only (instrument id, product id,
maturity name and start, contract month, last trading date), so any listed
contract record can be pinned: a Futures ``FuturesInstrument`` or the plain
:class:`ContractListing` used by families that must not import Futures.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from ....core.calendar.types import YearMonth
from ...base.types import InstrumentReference
from ...specifications.identifiers import InstrumentId, ProductId
from ..exceptions import ObservableReferenceError

__all__ = [
    "AveragingFixing",
    "ContractListing",
    "PinnedFuturesReference",
    "PinnedPrice",
    "PinnedReferenceError",
    "custom_fixings",
    "front_month_fixings",
    "named_month_fixings",
    "nearby_fixings",
]

#: Words and tokens that describe a position in the chain rather than a listed contract.
_RELATIVE = re.compile(
    r"front|nearby|generic|continuous|rolling|active|prompt[-_ ]?month|next[-_ ]?month"
    r"|(^|[^a-z0-9])[cm]\d{1,2}$|\b\d+(st|nd|rd|th)\b"
    r"|^[a-z]{1,4}\d{1,2}(\s+[a-z]+)?$",  # generic tickers: a root and a chain rank, e.g. CL1 or CO2 Comdty
    re.IGNORECASE,
)


class PinnedReferenceError(ObservableReferenceError):
    """A pinned contract reference or fixing schedule is invalid."""


class PinnedPrice(StrEnum):
    """Which price of a pinned reference contract is used."""

    FINAL_SETTLEMENT = "final_settlement"
    DAILY_SETTLEMENT = "daily_settlement"


@dataclass(frozen=True, slots=True, kw_only=True)
class ContractListing:
    """The facts about one listed futures contract that pinning needs."""

    instrument_id: InstrumentId
    product_id: ProductId
    maturity: str
    maturity_start: date
    last_trading_date: date | None
    contract_month: YearMonth | None = None

    def __post_init__(self):
        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "product_id", ProductId(self.product_id))
        if type(self.maturity_start) is not date:
            raise PinnedReferenceError("maturity_start must be a date")
        if self.last_trading_date is not None and type(self.last_trading_date) is not date:
            raise PinnedReferenceError("last_trading_date must be a date")


@dataclass(frozen=True, slots=True, kw_only=True)
class PinnedFuturesReference:
    """One exact listed contract that a price settles or fixes against.

    ``maturity`` is the referenced contract's maturity name (``2027-03``,
    ``2027-03-17``, ``Q1-2027``) and must name a dated maturity; ids and
    maturities that describe a chain position (``front``, ``nearby``,
    ``CL1``, ``M1``, ``2nd``) are refused, because the reference must not move
    when the chain rolls. ``price`` says whether the final or the daily
    settlement price of that contract is used.
    """

    instrument_id: InstrumentId
    product_id: ProductId
    maturity: str
    contract_month: YearMonth | None = None
    price: PinnedPrice = PinnedPrice.FINAL_SETTLEMENT

    def __post_init__(self):
        _check_pin(self)

    @classmethod
    def to(cls, contract, *, price: PinnedPrice = PinnedPrice.FINAL_SETTLEMENT):
        """A pinned reference to the listed ``contract``."""
        identity, product, maturity, month, _, _ = _facts(contract, cls._error())
        return cls(instrument_id=identity, product_id=product, maturity=maturity, contract_month=month, price=price)

    @classmethod
    def _error(cls) -> type[Exception]:
        return PinnedReferenceError

    @property
    def fixing_key(self) -> str:
        """The key under which this contract's prices are supplied: ``instrument_id:price``."""
        return f"{self.instrument_id}:{self.price.value}"

    def matches(self, instrument) -> bool:
        """True if ``instrument`` is the pinned contract."""
        return (getattr(instrument, "instrument_id", None) == self.instrument_id
                and getattr(instrument, "product_id", None) == self.product_id)

    def as_instrument_reference(self, role: str = "settlement_reference") -> InstrumentReference:
        return InstrumentReference(instrument_id=self.instrument_id, role=role)


def _check_pin(pin) -> None:
    error = type(pin)._error()
    object.__setattr__(pin, "instrument_id", InstrumentId(pin.instrument_id))
    object.__setattr__(pin, "product_id", ProductId(pin.product_id))
    object.__setattr__(pin, "price", PinnedPrice(pin.price))
    if not isinstance(pin.maturity, str) or not pin.maturity.strip():
        raise error("A pinned reference names the referenced maturity")
    object.__setattr__(pin, "maturity", pin.maturity.strip())
    if pin.contract_month is not None and not isinstance(pin.contract_month, YearMonth):
        raise error("contract_month must be a YearMonth")
    for name in ("instrument_id", "maturity"):
        if _RELATIVE.search(str(getattr(pin, name))):
            raise error(f"{name} {getattr(pin, name)!r} describes a chain position; pin the exact listed contract")
    if not re.search(r"\d{4}", pin.maturity):
        raise error(f"Maturity {pin.maturity!r} does not name a dated contract")


@dataclass(frozen=True, slots=True, kw_only=True)
class AveragingFixing:
    """One fixing day, and the exact contract whose settlement price is used that day (if a future)."""

    day: date
    future: PinnedFuturesReference | None = None

    def __post_init__(self):
        if type(self.day) is not date:
            raise PinnedReferenceError("A fixing day is a date")
        if self.future is not None and not isinstance(self.future, PinnedFuturesReference):
            raise PinnedReferenceError("A fixing's future is a PinnedFuturesReference")


def _facts(contract, error=PinnedReferenceError):
    """(instrument id, product id, maturity name, contract month, sort start, last trading date)."""
    try:
        maturity = contract.maturity
        if isinstance(maturity, str):
            return (contract.instrument_id, contract.product_id, maturity, contract.contract_month,
                    contract.maturity_start, contract.last_trading_date)
        return (contract.instrument_id, contract.product_id, maturity.name, maturity.contract_month,
                maturity.start, contract.last_trading_date)
    except AttributeError as exc:
        raise error("Pin a listed contract: it needs an id, product, maturity and last trading date") from exc


def _days(days: Sequence[date], error) -> tuple[date, ...]:
    days = tuple(days)
    if not days or list(days) != sorted(set(days)):
        raise error("Fixing days are a non-empty ordered list without repeats")
    return days


def _pin(contract, pin_type, error) -> PinnedFuturesReference:
    identity, product, maturity, month, _, _ = _facts(contract, error)
    return pin_type(instrument_id=identity, product_id=product, maturity=maturity, contract_month=month,
                    price=PinnedPrice.DAILY_SETTLEMENT)


def nearby_fixings(days: Sequence[date], chain: Sequence, *, nearby: int = 1, roll_before_expiry: int = 0,
                   pin_type: type[PinnedFuturesReference] = PinnedFuturesReference) -> tuple[AveragingFixing, ...]:
    """Pin, for each fixing day, the ``nearby``-th contract of ``chain`` on that day.

    A contract counts as nearby up to its last trading day; with
    ``roll_before_expiry`` = n it stops being used n fixing days earlier
    (counted among ``days``, so a contract expiring after the window is used
    to the window's end). The result is a fixed schedule.
    """
    error = pin_type._error()
    days = _days(days, error)
    if type(roll_before_expiry) is not int or roll_before_expiry < 0:
        raise error("roll_before_expiry is a non-negative number of fixing days")
    if type(nearby) is not int or nearby < 1:
        raise error("nearby is 1 for the first nearby contract, 2 for the second, and so on")
    facts = sorted(((c, _facts(c, error)) for c in chain), key=lambda item: item[1][4])
    if len({f[1] for _, f in facts}) > 1:
        raise error("A nearby chain holds contracts of one product")
    cutoffs = []
    for _contract, fact in facts:
        last = fact[5]
        if last is None:
            raise error(f"{fact[0]} has no last trading day")
        if last > days[-1]:  # expires after the window: any roll falls outside it
            cutoffs.append(days[-1])
            continue
        eligible = [i for i, d in enumerate(days) if d <= last]
        cutoffs.append(days[eligible[-1] - roll_before_expiry] if eligible
                       and eligible[-1] >= roll_before_expiry else None)
    fixings = []
    for day in days:
        live = [c for (c, _), cut in zip(facts, cutoffs, strict=True) if cut is not None and day <= cut]
        if len(live) < nearby:
            rank = "front month" if nearby == 1 else f"nearby contract number {nearby}"
            raise error(f"No contract in the chain is the {rank} on {day}")
        fixings.append(AveragingFixing(day=day, future=_pin(live[nearby - 1], pin_type, error)))
    return tuple(fixings)


def front_month_fixings(days: Sequence[date], chain: Sequence, *, roll_before_expiry: int = 0,
                        pin_type: type[PinnedFuturesReference] = PinnedFuturesReference
                        ) -> tuple[AveragingFixing, ...]:
    """The first nearby contract on each day; see :func:`nearby_fixings`."""
    return nearby_fixings(days, chain, nearby=1, roll_before_expiry=roll_before_expiry, pin_type=pin_type)


def named_month_fixings(days: Sequence[date], contract, *,
                        pin_type: type[PinnedFuturesReference] = PinnedFuturesReference) -> tuple[AveragingFixing, ...]:
    """The one named ``contract`` on every day; refused if a day falls after its last trading day."""
    error = pin_type._error()
    days = _days(days, error)
    identity, *_, last = _facts(contract, error)
    if last is not None and days[-1] > last:
        raise error(f"{identity} stops trading on {last}, before the fixing day {days[-1]}")
    pin = _pin(contract, pin_type, error)
    return tuple(AveragingFixing(day=d, future=pin) for d in days)


def custom_fixings(days: Sequence[date], chain: Sequence, rule: Callable[[date, tuple], object], *,
                   pin_type: type[PinnedFuturesReference] = PinnedFuturesReference) -> tuple[AveragingFixing, ...]:
    """Each day's contract chosen by ``rule(day, live_contracts)``, from the contracts still trading that day.

    The rule must return one of the contracts it was given; a contract past
    its last trading day is never offered.
    """
    error = pin_type._error()
    days = _days(days, error)
    contracts = tuple(sorted(chain, key=lambda c: _facts(c, error)[4]))
    fixings = []
    for day in days:
        live = tuple(c for c in contracts if (_facts(c, error)[5] or date.max) >= day)
        chosen = rule(day, live)
        if not any(chosen is c for c in live):
            raise error(f"The roll rule chose a contract that is not trading on {day}")
        fixings.append(AveragingFixing(day=day, future=_pin(chosen, pin_type, error)))
    return tuple(fixings)
