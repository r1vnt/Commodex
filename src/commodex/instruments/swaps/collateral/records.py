"""Supplied collateral records: exposures, balances, requirements, calls and transfers.

Every amount here is supplied by an external system (a collateral platform,
a clearing house statement, a valuation agent). Swaps records them, checks
them and applies the agreed contractual arithmetic; it never models margin
or values the swap.

Amounts are positive. ``held_by`` says whose side the amount sits on:

==================  ===================================================================
``EXPOSURE``        the role the swap is worth money to (it would call collateral)
``BALANCE``         the role currently holding the collateral
``REQUIREMENT``     the role that must post (cleared initial or variation margin)
``CALL``            the role that made the call
``TRANSFER``        the role that received the transfer
``INTEREST``        the role that received the interest
``RETURN``          the role the collateral was returned to
==================  ===================================================================
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ....core.conventions.collateral.enums import MarginType
from ...base.parties import PartyRole
from ..exceptions import SwapValidationError
from ..identifiers import CurrencyCode

__all__ = ["CollateralRecord", "CollateralRecordKind", "MarginType", "latest_records"]


class CollateralRecordKind(StrEnum):
    EXPOSURE = "exposure"
    BALANCE = "balance"
    REQUIREMENT = "requirement"
    CALL = "call"
    TRANSFER = "transfer"
    INTEREST = "interest"
    RETURN = "return"


@dataclass(frozen=True, slots=True, kw_only=True)
class CollateralRecord:
    """One supplied collateral figure, with who supplied it and when it was received."""

    record_id: str
    kind: CollateralRecordKind
    amount: Decimal
    currency: CurrencyCode
    as_of: date  # the valuation or statement date the figure is for
    received_at: datetime  # when Commodex received it; compared with the knowledge cutoff
    source: str  # the platform, clearing house or agent that supplied it
    held_by: PartyRole | None = None
    margin_type: MarginType = MarginType.VARIATION_MARGIN
    agreement_id: str | None = None  # the bilateral agreement, when not cleared
    clearing_house: str | None = None  # the clearing house, when cleared

    def __post_init__(self):
        if not isinstance(self.record_id, str) or not self.record_id.strip():
            raise SwapValidationError("A collateral record needs a record_id")
        object.__setattr__(self, "kind", CollateralRecordKind(self.kind))
        if isinstance(self.amount, (bool, float)):
            raise SwapValidationError("A collateral amount is exact; pass a Decimal, int or string")
        object.__setattr__(self, "amount", Decimal(str(self.amount)))
        if not self.amount.is_finite() or self.amount < 0:
            raise SwapValidationError("State a collateral amount as positive; held_by gives its side")
        object.__setattr__(self, "currency", CurrencyCode(self.currency))
        if type(self.as_of) is not date:
            raise SwapValidationError("as_of must be a date")
        if not isinstance(self.received_at, datetime) or self.received_at.utcoffset() is None:
            raise SwapValidationError("received_at must be a timezone-aware datetime")
        if not isinstance(self.source, str) or not self.source.strip():
            raise SwapValidationError("A collateral record names who supplied it")
        if self.held_by is not None:
            object.__setattr__(self, "held_by", PartyRole(self.held_by))
        elif self.amount and self.kind is not CollateralRecordKind.INTEREST:
            raise SwapValidationError(f"A non-zero {self.kind.value} record says which side it is on (held_by)")
        object.__setattr__(self, "margin_type", MarginType(self.margin_type))
        if self.agreement_id is not None and self.clearing_house is not None:
            raise SwapValidationError("A collateral record is either bilateral or cleared, not both")

    @property
    def cleared(self) -> bool:
        return self.clearing_house is not None


def latest_records(records: Iterable[CollateralRecord], *, known_at: datetime | None = None
                   ) -> dict[tuple[CollateralRecordKind, MarginType], CollateralRecord]:
    """The latest record of each kind and margin type: latest ``as_of``, then latest received.

    Records received after ``known_at`` are ignored.
    """
    latest: dict[tuple[CollateralRecordKind, MarginType], CollateralRecord] = {}
    for r in records:
        if known_at is not None and r.received_at > known_at:
            continue
        key = (r.kind, r.margin_type)
        current = latest.get(key)
        if current is None or (r.as_of, r.received_at) > (current.as_of, current.received_at):
            latest[key] = r
    return latest
