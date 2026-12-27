"""Bilateral collateral: the agreed call arithmetic on a supplied exposure and balance.

Under the swap's ``CollateralTerms`` the role the swap is worth money to
(the exposure holder, ``R``) may require collateral:

    required = max(exposure - threshold, 0)
    held     = balance held by R, or minus the balance held by the other side
    transfer = required - held

A positive transfer moves to ``R``; a negative one is returned by ``R``.
When the other side holds collateral and ``R`` is now owed some, the
transfer is split: first the other side returns what ``R`` posted
(``returned``), then it delivers the rest (``delivered``). A transfer below
the minimum transfer amount is not called.
Deliveries round up and returns round down to ``rounding``, so rounding
never leaves the exposure holder short. The exposure itself is supplied:
valuing the swap is outside this package.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

from ...base.parties import PartyRole
from ..exceptions import SwapValidationError
from ..terms import CollateralTerms
from .records import CollateralRecord, CollateralRecordKind

__all__ = ["CollateralCall", "bilateral_call"]


@dataclass(frozen=True, slots=True, kw_only=True)
class CollateralCall:
    """The collateral to move under the agreement for one valuation date. ``amount`` is zero when none moves."""

    as_of: date
    amount: Decimal
    currency: str
    deliverer: PartyRole | None
    receiver: PartyRole | None
    kind: str  # "delivery", "return", "return_and_delivery" or "none"
    required: Decimal  # collateral the exposure holder may hold after the transfer
    held: Decimal  # collateral held by the exposure holder before it (negative: held by the other side)
    unrounded: Decimal
    returned: Decimal = Decimal(0)  # part of ``amount`` that hands back collateral the receiver had posted
    delivered: Decimal = Decimal(0)  # part of ``amount`` that is new collateral
    below_minimum_transfer: bool = False
    exposure_record: str = ""
    balance_record: str | None = None


def _other(roles: frozenset[PartyRole], role: PartyRole) -> PartyRole:
    others = [r for r in roles if r is not role]
    if len(others) != 1:
        raise SwapValidationError(f"Cannot tell the other side of {role.value} among {sorted(r.value for r in roles)}")
    return others[0]


def bilateral_call(terms: CollateralTerms, exposure: CollateralRecord, balance: CollateralRecord | None, *,
                   roles: frozenset[PartyRole]) -> CollateralCall:
    """The delivery or return due on ``exposure.as_of`` under ``terms``, from supplied figures only."""
    if not isinstance(terms, CollateralTerms) or terms.cleared:
        raise SwapValidationError("A bilateral call needs the swap's bilateral CollateralTerms")
    if exposure.kind is not CollateralRecordKind.EXPOSURE:
        raise SwapValidationError(f"{exposure.record_id} is a {exposure.kind.value} record, not an exposure")
    if balance is not None and balance.kind is not CollateralRecordKind.BALANCE:
        raise SwapValidationError(f"{balance.record_id} is a {balance.kind.value} record, not a balance")
    for record in (exposure, balance):
        if record is not None and record.currency != terms.currency:
            raise SwapValidationError(f"{record.record_id} is in {record.currency}; the agreement calls in "
                                      f"{terms.currency}. Convert it under the agreement first")
        if record is not None and record.cleared:
            raise SwapValidationError(f"{record.record_id} is a cleared record; bilateral terms do not apply")
    if balance is not None and balance.as_of > exposure.as_of:
        raise SwapValidationError("The balance is dated after the exposure it is compared with")
    holder = exposure.held_by
    if holder is None or holder not in roles or (balance is not None and balance.held_by not in (*roles, None)):
        raise SwapValidationError("Exposure and balance must be held by the swap's roles")
    other = _other(roles, holder) if holder is not None else None
    required = max(exposure.amount - (terms.threshold or Decimal(0)), Decimal(0)) if holder else Decimal(0)
    held = Decimal(0)
    if balance is not None and balance.amount:
        held = balance.amount if balance.held_by is holder else -balance.amount
    unrounded = required - held
    step = terms.rounding
    amount = abs(unrounded)
    if step:
        rounding = ROUND_CEILING if unrounded > 0 else ROUND_FLOOR
        amount = (amount / step).to_integral_value(rounding=rounding) * step
    below = bool(amount) and terms.minimum_transfer is not None and amount < terms.minimum_transfer
    if below or not amount:
        return CollateralCall(as_of=exposure.as_of, amount=Decimal(0), currency=str(terms.currency), deliverer=None,
                              receiver=None, kind="none", required=required, held=held, unrounded=unrounded,
                              below_minimum_transfer=below, exposure_record=exposure.record_id,
                              balance_record=None if balance is None else balance.record_id)
    deliver = unrounded > 0
    if deliver:
        returned = min(amount, -held) if held < 0 else Decimal(0)
    else:
        returned = amount  # R holds more than it may: every unit moved is a return
    delivered = amount - returned
    kind = "return" if not delivered else ("delivery" if not returned else "return_and_delivery")
    return CollateralCall(as_of=exposure.as_of, amount=amount, currency=str(terms.currency),
                          deliverer=other if deliver else holder, receiver=holder if deliver else other,
                          kind=kind, required=required, held=held, unrounded=unrounded, returned=returned,
                          delivered=delivered, exposure_record=exposure.record_id,
                          balance_record=None if balance is None else balance.record_id)
