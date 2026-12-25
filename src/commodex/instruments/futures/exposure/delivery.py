"""Delivery obligations as exposure.

After expiry a futures holding can be zero while a delivery is still owed:
the short must deliver and the long must take delivery and pay. These
obligations are reported as their own exposure records until the delivery
case closes. A case replaced by an alternative (EFP, ADP, cash
substitution) is no longer a delivery obligation from the time it was
agreed. The stage reported is the stage at the cutoff, and the quantity is
the tendered quantity (within tolerance) where the tender states one in the
contract's unit; otherwise contracts x contract size.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal

from ..delivery.handoff import DeliveryCase
from .contracts import ExposureKind, FuturesExposure, build_exposure

__all__ = ["delivery_exposures", "open_delivery_cases"]


def open_delivery_cases(cases: Iterable[DeliveryCase], as_of: datetime) -> tuple[DeliveryCase, ...]:
    """Cases assigned by ``as_of`` and not yet closed or replaced at that time."""
    found = []
    for case in cases:
        if case.assignment.assigned_at > as_of:
            continue
        if case.closed_at is not None and case.closed_at <= as_of:
            continue
        if case.alternative is not None and case.alternative.agreed_at <= as_of:
            continue
        found.append(case)
    return tuple(sorted(found, key=lambda c: c.obligation_id))


def _tendered_quantity(case: DeliveryCase) -> tuple[Decimal | None, str]:
    """The assignment's share of the tendered quantity, or None for the contractual quantity."""
    candidate = case.tender.candidate
    if candidate is None or candidate.unit != case.instrument.economics.size_unit:
        return None, "contracts x contract size"
    return candidate.quantity * case.assignment.contracts / case.tender.contracts, "tendered quantity"


def delivery_exposures(cases: Iterable[DeliveryCase], *, as_of: datetime) -> tuple[FuturesExposure, ...]:
    """Short (deliver) and long (receive) exposure for every open delivery case at ``as_of``."""
    found = []
    for case in open_delivery_cases(cases, as_of):
        stage = case.stage_at(as_of)
        quantity, basis = _tendered_quantity(case)
        note = f"obligation {case.obligation_id}; quantity: {basis}"
        for account, sign, suffix in ((case.tender.account_id, -1, "deliver"),
                                      (case.assignment.long_account, 1, "receive")):
            found.append(build_exposure(
                kind=ExposureKind.DELIVERY_OBLIGATION, instrument=case.instrument, account_id=account,
                contracts=sign * case.assignment.contracts, as_of=as_of, status=stage.value,
                suffix=f"{case.obligation_id}:{suffix}", note=note,
                quantity=None if quantity is None else sign * quantity))
    return tuple(found)
