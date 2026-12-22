"""Physical delivery obligations: construction, positions, period splits and consolidation.

:class:`PhysicalObligation` carries a non-negative quantity flowing from the
``payer_id`` (deliverer) to the ``receiver_id``. Positions are reported per
party, commodity, unit and location, and those dimensions are never mixed.
Unit conversion belongs to :mod:`commodex.core.units`, and netting eligibility
to :func:`~.netting.net_obligations`.

Period splits pro-rate a quantity over calendar days of half-open
:class:`SettlementPeriod` windows. Contracts that schedule by hours or by gas
day should split the resolved Calendar delivery schedule instead.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from decimal import Decimal
from types import MappingProxyType

from ...calendar.types import DeliveryPeriod
from ..enums import RoundingMode
from .base import (
    default_obligation_id,
    exact_date,
    exact_int,
    optional_text,
    require_text,
    resolve_direction,
)
from .enums import SettlementEvent
from .protocols import VersionedSettlementConvention
from .types import PhysicalObligation, SettlementObligation, SettlementPeriod

__all__ = [
    "consolidate_deliveries",
    "delivery_balances",
    "physical_obligation_from_quantity",
    "signed_delivery_quantity",
    "split_delivery_by_period",
]

DeliveryKey = tuple[str, str, str, str]
"""``(party, commodity_id, quantity_unit, delivery_location)``."""


def _physical(obligations: Iterable[SettlementObligation]) -> tuple[PhysicalObligation, ...]:
    items = tuple(obligations)
    if not all(isinstance(ob, SettlementObligation) for ob in items):
        raise TypeError("Expected SettlementObligation instances")
    return tuple(ob for ob in items if isinstance(ob, PhysicalObligation))


def physical_obligation_from_quantity(
    signed_quantity: Decimal | int,
    *,
    convention: VersionedSettlementConvention,
    contract_id: str,
    positive_deliverer: str,
    positive_receiver: str,
    due_date: date,
    quantity_unit: str,
    commodity_id: str,
    delivery_location: str,
    delivery_period: SettlementPeriod | DeliveryPeriod,
    event: SettlementEvent | str = SettlementEvent.PHYSICAL_DELIVERY,
    obligation_id: str | None = None,
    emit_zero: bool = False,
) -> PhysicalObligation | None:
    """Build a delivery from a signed quantity, or ``None`` for zero.

    A positive quantity is delivered by ``positive_deliverer`` (a seller or
    short position) to ``positive_receiver``. A negative quantity reverses them.
    """
    if not isinstance(convention, VersionedSettlementConvention):
        raise TypeError("convention needs convention_id and version attributes")
    direction = resolve_direction(
        signed_quantity, positive_payer=positive_deliverer, positive_receiver=positive_receiver
    )
    if direction.magnitude == 0 and not emit_zero:
        return None
    ob_id = optional_text(obligation_id, "obligation_id") or default_obligation_id(
        contract_id, event, due_date, "physical"
    )
    return PhysicalObligation(
        obligation_id=ob_id,
        contract_id=require_text(contract_id, "contract_id"),
        payer_id=direction.payer_id,
        receiver_id=direction.receiver_id,
        due_date=exact_date(due_date, "due_date"),
        convention_id=convention.convention_id,
        reference_version=convention.version,
        quantity=direction.magnitude,
        quantity_unit=quantity_unit,
        commodity_id=commodity_id,
        delivery_location=delivery_location,
        delivery_period=delivery_period,
    )


def signed_delivery_quantity(obligation: PhysicalObligation, party_id: str) -> Decimal:
    """``+quantity`` if ``party_id`` receives, ``-quantity`` if it delivers, else zero."""
    if not isinstance(obligation, PhysicalObligation):
        raise TypeError("Expected PhysicalObligation")
    party = require_text(party_id, "party_id")
    if party == obligation.receiver_id:
        return obligation.quantity
    if party == obligation.payer_id:
        return -obligation.quantity
    return Decimal(0)


def delivery_balances(obligations: Iterable[SettlementObligation]) -> Mapping[DeliveryKey, Decimal]:
    """Net position per ``(party, commodity, unit, location)``: positive means net receipt.

    Cash obligations are ignored. Different units or locations are never combined.
    """
    balances: dict[DeliveryKey, Decimal] = {}
    for ob in _physical(obligations):
        dims = (ob.commodity_id, ob.quantity_unit, ob.delivery_location)
        rx, tx = (ob.receiver_id, *dims), (ob.payer_id, *dims)
        balances[rx] = balances.get(rx, Decimal(0)) + ob.quantity
        balances[tx] = balances.get(tx, Decimal(0)) - ob.quantity
    return MappingProxyType(dict(sorted(balances.items())))


def split_delivery_by_period(
    obligation: PhysicalObligation,
    periods: Sequence[SettlementPeriod],
    *,
    decimal_places: int | None = None,
    rounding: RoundingMode | str = RoundingMode.HALF_EVEN,
) -> tuple[PhysicalObligation, ...]:
    """Pro-rate a delivery over contiguous sub-periods by calendar days.

    The periods must tile the obligation's :class:`SettlementPeriod` exactly:
    ordered, contiguous, and with no gaps or overhang. With ``decimal_places``,
    every part except the last is rounded, and the last takes the remainder,
    so the parts always sum to the original quantity. Part ids are
    ``"{id}#{period start}"``.
    """
    if not isinstance(obligation, PhysicalObligation):
        raise TypeError("Expected PhysicalObligation")
    whole = obligation.delivery_period
    if not isinstance(whole, SettlementPeriod):
        raise TypeError("Only SettlementPeriod deliveries can be split by calendar days")
    parts = tuple(periods)
    if not parts or not all(isinstance(p, SettlementPeriod) for p in parts):
        raise ValueError("Supply one or more SettlementPeriod parts")
    if parts[0].start != whole.start or parts[-1].end != whole.end:
        raise ValueError("Parts must start and end with the delivery period")
    if any(a.end != b.start for a, b in zip(parts, parts[1:])):
        raise ValueError("Parts must be contiguous and ordered")
    if decimal_places is not None:
        exact_int(decimal_places, "decimal_places", allow_negative=False)
    mode = RoundingMode(rounding).decimal_rounding

    total_days = Decimal((whole.end - whole.start).days)
    quantities: list[Decimal] = []
    for part in parts[:-1]:
        share = obligation.quantity * Decimal((part.end - part.start).days) / total_days
        if decimal_places is not None:
            share = share.quantize(Decimal(1).scaleb(-decimal_places), rounding=mode)
        quantities.append(share)
    remainder = obligation.quantity - sum(quantities, Decimal(0))
    if remainder < 0:
        raise ValueError("Rounding left a negative remainder; use more decimal places")
    quantities.append(remainder)

    return tuple(
        PhysicalObligation(
            obligation_id=f"{obligation.obligation_id}#{part.start.isoformat()}",
            contract_id=obligation.contract_id,
            payer_id=obligation.payer_id,
            receiver_id=obligation.receiver_id,
            due_date=obligation.due_date,
            convention_id=obligation.convention_id,
            reference_version=obligation.reference_version,
            quantity=qty,
            quantity_unit=obligation.quantity_unit,
            commodity_id=obligation.commodity_id,
            delivery_location=obligation.delivery_location,
            delivery_period=part,
        )
        for part, qty in zip(parts, quantities)
    )


def _period_key(period: object) -> object:
    """Hashable identity for a delivery period. Unhashable periods only merge with themselves."""
    try:
        hash(period)
    except TypeError:
        return ("unhashable", id(period))
    return period


def consolidate_deliveries(
    obligations: Iterable[PhysicalObligation],
) -> tuple[PhysicalObligation, ...]:
    """Merge same-route deliveries into one obligation per route.

    Two deliveries share a route when the parties (in the same direction),
    commodity, unit, location, delivery period, due date, contract and
    convention reference all match. Quantities add. Opposite flows are *not*
    offset, because that would be netting. The merged id joins the source ids
    with ``"+"``. Output order follows each route's first appearance.
    """
    items = tuple(obligations)
    if not all(isinstance(ob, PhysicalObligation) for ob in items):
        raise TypeError("Expected PhysicalObligation instances")
    groups: dict[tuple[object, ...], list[PhysicalObligation]] = {}
    for ob in items:
        key = (ob.payer_id, ob.receiver_id, ob.commodity_id, ob.quantity_unit, ob.delivery_location,
               _period_key(ob.delivery_period), ob.due_date, ob.contract_id,
               str(ob.convention_id), str(ob.reference_version))
        groups.setdefault(key, []).append(ob)
    merged: list[PhysicalObligation] = []
    for group in groups.values():
        if len(group) == 1:
            merged.append(group[0])
            continue
        first = group[0]
        merged.append(PhysicalObligation(
            obligation_id="+".join(ob.obligation_id for ob in group),
            contract_id=first.contract_id,
            payer_id=first.payer_id,
            receiver_id=first.receiver_id,
            due_date=first.due_date,
            convention_id=first.convention_id,
            reference_version=first.reference_version,
            quantity=sum((ob.quantity for ob in group), Decimal(0)),
            quantity_unit=first.quantity_unit,
            commodity_id=first.commodity_id,
            delivery_location=first.delivery_location,
            delivery_period=first.delivery_period,
        ))
    return tuple(merged)
