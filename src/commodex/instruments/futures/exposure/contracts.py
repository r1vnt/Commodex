"""Contractual exposure of futures holdings.

An exposure record states what an account is committed to: contracts,
physical quantity, delivery period and settlement currency. It is a
contractual fact, not a risk measure: nothing here calculates delta,
value-at-risk or hedge ratios.

Long and short sides are separate records. Netting happens only where a
caller asks for it (see :mod:`.maturity`).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ..base import FuturesHolding, FuturesInstrument
from ..enums import ContractSizeClass, HoldingStatus
from ..exceptions import FuturesValidationError
from ..positions.ledger import PositionLedger

__all__ = [
    "ExposureKind",
    "ExposureSide",
    "FuturesExposure",
    "delivery_period_of",
    "ledger_exposures",
    "position_exposures",
    "settlement_currency_of",
]


class ExposureKind(StrEnum):
    POSITION = "position"  # open futures contracts
    DELIVERY_OBLIGATION = "delivery_obligation"  # a delivery still owed after the contracts closed


class ExposureSide(StrEnum):
    LONG = "long"  # receives the commodity (or gains as the price rises)
    SHORT = "short"


def delivery_period_of(instrument: FuturesInstrument) -> tuple[date, date]:
    """The delivery window if the contract states one, else the maturity period."""
    terms = instrument.delivery_terms
    if terms is not None and terms.delivery_start is not None:
        return terms.delivery_start, terms.delivery_end
    return instrument.maturity.start, instrument.maturity.end


def settlement_currency_of(instrument: FuturesInstrument) -> str:
    return instrument.settlement_terms.settlement_currency or instrument.economics.currency


@dataclass(frozen=True, slots=True, kw_only=True)
class FuturesExposure:
    """One side of one account's commitment in one contract.

    ``contracts`` and ``quantity`` are signed: positive long, negative
    short. ``quantity`` is physical, in ``unit`` (the contract's size
    unit), so contracts of different sizes combine correctly.
    """

    exposure_id: str
    kind: ExposureKind
    side: ExposureSide
    account_id: str
    instrument_id: str
    product_id: str
    commodity_id: str
    contracts: int
    quantity: Decimal
    unit: str
    delivery_start: date
    delivery_end: date
    maturity: str
    settlement_currency: str
    point_value: Decimal  # settlement currency per quoted unit per contract
    size_class: ContractSizeClass
    deliverable: bool
    as_of: datetime
    status: str = ""  # holding status or delivery stage
    note: str = ""

    def __post_init__(self):
        if type(self.contracts) is not int:
            raise FuturesValidationError("contracts is a whole number")
        if (self.side is ExposureSide.LONG) != (self.contracts > 0) or (self.quantity > 0) != (self.contracts > 0):
            raise FuturesValidationError("Long exposures are positive and short exposures negative")


def build_exposure(*, kind, instrument: FuturesInstrument, account_id, contracts: int, as_of: datetime, status: str,
                   suffix: str, note: str = "", quantity: Decimal | None = None) -> FuturesExposure:
    start, end = delivery_period_of(instrument)
    side = ExposureSide.LONG if contracts > 0 else ExposureSide.SHORT
    economics = instrument.economics
    return FuturesExposure(
        exposure_id=f"{kind.value}:{account_id}:{instrument.instrument_id}:{suffix}", kind=kind, side=side,
        account_id=str(account_id), instrument_id=str(instrument.instrument_id),
        product_id=str(instrument.product_id), commodity_id=str(instrument.commodity.commodity_id),
        contracts=contracts, quantity=economics.contract_size * contracts if quantity is None else quantity,
        unit=economics.size_unit,
        delivery_start=start, delivery_end=end, maturity=instrument.maturity.name,
        settlement_currency=settlement_currency_of(instrument), point_value=economics.multiplier,
        size_class=economics.size_class, deliverable=instrument.settlement_terms.deliverable, as_of=as_of,
        status=status, note=note)


def position_exposures(holding: FuturesHolding) -> tuple[FuturesExposure, ...]:
    """The long and short sides of ``holding`` as separate records (zero sides omitted).

    An expired holding has no position exposure; any delivery still owed
    is reported by :mod:`.delivery`.
    """
    if holding.status is HoldingStatus.EXPIRED:
        return ()
    status = holding.status.value if holding.status is not None else ""
    found = []
    for contracts, suffix in ((holding.long_contracts, "long"), (-holding.short_contracts, "short")):
        if contracts:
            found.append(build_exposure(kind=ExposureKind.POSITION, instrument=holding.instrument,
                                   account_id=holding.account_id, contracts=contracts, as_of=holding.as_of,
                                   status=status, suffix=suffix))
    return tuple(found)


def ledger_exposures(ledger: PositionLedger, instruments: Iterable[FuturesInstrument], *, as_of: datetime,
                     known_at: datetime | None = None, accounts: Iterable[str] | None = None
                     ) -> tuple[FuturesExposure, ...]:
    """Position exposures of every account (or the given ones) in ``instruments``, from the ledger.

    Ordered by instrument then account, so repeated runs give the same output.
    """
    wanted = None if accounts is None else {str(a) for a in accounts}
    found = []
    for instrument in sorted(instruments, key=lambda i: str(i.instrument_id)):
        for account in sorted(ledger.accounts_in(instrument.instrument_id), key=str):
            if wanted is not None and str(account) not in wanted:
                continue
            holding = ledger.holding(account, instrument, as_of, known_at=known_at)
            found.extend(position_exposures(holding))
    return tuple(found)
