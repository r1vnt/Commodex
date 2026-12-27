"""Cleared swap margin: supplied requirements and balances, compared per margin type.

The clearing house sets initial and variation margin under its own rules,
so both are supplied. Swaps records the latest requirement and balance of
each margin type and reports the shortfall or excess between them. Initial
margin is a returnable deposit, never profit or loss. Variation margin is
either settled-to-market (a payment that settles the swap's value) or
collateralised-to-market (collateral that is returned, with interest where
agreed); the clearing house's rules decide which.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from ...base.parties import PartyRole
from ..exceptions import SwapValidationError
from .records import CollateralRecord, CollateralRecordKind, MarginType, latest_records

__all__ = ["ClearedMarginLine", "VariationTreatment", "cleared_margin"]


class VariationTreatment(StrEnum):
    SETTLED_TO_MARKET = "settled_to_market"  # a settlement payment: the swap's value is reset to zero
    COLLATERALISED_TO_MARKET = "collateralised_to_market"  # collateral, returned when no longer required


@dataclass(frozen=True, slots=True, kw_only=True)
class ClearedMarginLine:
    """One margin type at a clearing house: what is required, what is posted, and the difference."""

    clearing_house: str
    margin_type: MarginType
    currency: str
    poster: PartyRole  # the role that must post
    required: Decimal | None  # None while no requirement has been supplied
    posted: Decimal  # posted by ``poster``; collateral the poster holds back counts as zero
    requirement_record: str | None
    balance_record: str | None

    @property
    def shortfall(self) -> Decimal | None:
        """Positive: the poster must post more. Negative: excess the clearing house may return."""
        return None if self.required is None else self.required - self.posted


def cleared_margin(records: Iterable[CollateralRecord], *, poster: PartyRole | str | None = None,
                   known_at: datetime | None = None) -> tuple[ClearedMarginLine, ...]:
    """The latest requirement and balance of each margin type, per clearing house.

    With ``poster`` given, only that side's lines. Without it, each line is
    for the side its requirement names, so both sides are reported; a balance
    with no requirement cannot say who must post and is left out.
    """
    wanted = None if poster is None else PartyRole(poster)
    by_house: dict[str, list[CollateralRecord]] = {}
    for r in records:
        if not r.cleared:
            raise SwapValidationError(f"{r.record_id} is bilateral; cleared margin reads clearing house records")
        if r.kind in (CollateralRecordKind.REQUIREMENT, CollateralRecordKind.BALANCE):
            by_house.setdefault(r.clearing_house, []).append(r)
    lines = []
    for house in sorted(by_house):
        latest = latest_records(by_house[house], known_at=known_at)
        types = sorted({m for (_, m) in latest}, key=lambda m: m.value)
        for margin_type in types:
            requirement = latest.get((CollateralRecordKind.REQUIREMENT, margin_type))
            balance = latest.get((CollateralRecordKind.BALANCE, margin_type))
            currencies = {r.currency for r in (requirement, balance) if r is not None}
            if len(currencies) > 1:
                raise SwapValidationError(f"{house} {margin_type.value} requirement and balance are in different "
                                          "currencies; convert them under the clearing house's rules first")
            side = wanted if wanted is not None else (None if requirement is None else requirement.held_by)
            if side is None:
                continue
            if requirement is not None and requirement.held_by not in (side, None):
                continue  # a requirement on the other side
            poster = side
            posted = Decimal(0)
            if balance is not None and balance.held_by is not poster:
                posted = balance.amount  # held by the clearing house side, posted by the poster
            lines.append(ClearedMarginLine(
                clearing_house=house, margin_type=margin_type, currency=str(next(iter(currencies))), poster=poster,
                required=None if requirement is None else requirement.amount, posted=posted,
                requirement_record=None if requirement is None else requirement.record_id,
                balance_record=None if balance is None else balance.record_id))
    return tuple(lines)
