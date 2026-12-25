"""Warehouse warrants and receipts delivered against a contract.

Warrants are the existing entitlement observations
(:class:`~commodex.instruments.observables.entitlements.warehouse_warrant.WarehouseWarrantObservation`).
:func:`check_warrants` confirms that the warrants tendered for an assignment
are deliverable: transferable status, deliverable grade, brand and location,
the right total weight (within the product's tolerance) and storage rent
paid up to the delivery day. Rent still owed is reported as days unpaid so
the supplied storage charge can be added to the invoice; nothing is priced
here.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ...observables.entitlements.types import RegistryEntitlementStatus
from ...observables.entitlements.warehouse_warrant import WarehouseWarrantObservation
from ..base import FuturesInstrument
from ..exceptions import FuturesValidationError
from ..types import exact_decimal
from .adjustments import DeliveryAdjustmentTerms
from .eligibility import DeliverableSpec, DeliveryCandidate, check_eligibility
from .invoicing import DeliveryCharge

__all__ = ["DELIVERABLE_STATUSES", "WarrantCheck", "WarrantIssue", "check_warrants", "warrant_candidate"]

DELIVERABLE_STATUSES = frozenset({RegistryEntitlementStatus.ON_WARRANT, RegistryEntitlementStatus.ISSUED,
                                  RegistryEntitlementStatus.ACTIVE})


@dataclass(frozen=True, slots=True, kw_only=True)
class WarrantIssue:
    warrant_id: str
    problem: str


@dataclass(frozen=True, slots=True, kw_only=True)
class WarrantCheck:
    warrant_ids: tuple[str, ...]
    total_weight: Decimal
    expected_weight: Decimal
    unit: str
    rent_unpaid_days: tuple[tuple[str, int], ...]  # (warrant id, days of rent owed up to delivery)
    issues: tuple[WarrantIssue, ...]
    rent_charges: tuple[DeliveryCharge, ...] = ()  # credits to the buyer for rent the seller still owes

    @property
    def deliverable(self) -> bool:
        return not self.issues

    @property
    def weight_difference(self) -> Decimal:
        return self.total_weight - self.expected_weight


def warrant_candidate(warrant: WarehouseWarrantObservation, *, delivery_day: date | None = None,
                      origin: str | None = None) -> DeliveryCandidate:
    """The warrant as a delivery candidate, for eligibility and adjustment rules."""
    return DeliveryCandidate(quantity=warrant.net_weight, unit=warrant.unit, grade=warrant.grade, brand=warrant.brand,
                             origin=origin, location=warrant.warehouse_location, delivery_day=delivery_day,
                             produced_on=warrant.issue_date)


def check_warrants(instrument: FuturesInstrument, warrants: Iterable[WarehouseWarrantObservation], *, contracts: int,
                   delivery_day: date, spec: DeliverableSpec | None = None,
                   terms: DeliveryAdjustmentTerms | None = None, rent_rate=None,
                   rent_source: str = "") -> WarrantCheck:
    """Check the warrants delivered for ``contracts`` contracts on ``delivery_day``.

    With ``rent_rate`` (settlement currency per size unit per day, from the
    warehouse tariff named by ``rent_source``), rent the seller has not paid
    up to the delivery day becomes a :class:`DeliveryCharge` crediting the
    buyer, ready to pass to :func:`~.invoicing.delivery_invoice`. Without a
    rate, unpaid rent is only reported in days.
    """
    if rent_rate is not None:
        rent_rate = exact_decimal(rent_rate, "rent_rate", positive=True, allow_zero=False)
        if not rent_source.strip():
            raise FuturesValidationError("A rent rate names its tariff (rent_source)")
    warrants = tuple(warrants)
    if not warrants:
        raise FuturesValidationError("No warrants were tendered")
    if type(contracts) is not int or contracts <= 0:
        raise FuturesValidationError("contracts is a positive whole number")
    economics = instrument.economics
    expected = economics.quantity(contracts)
    issues, rent, charges = [], [], []
    seen = set()
    total = Decimal(0)
    for warrant in warrants:
        if not isinstance(warrant, WarehouseWarrantObservation):
            raise FuturesValidationError("Expected WarehouseWarrantObservation records")
        wid = warrant.warrant_id
        if wid in seen:
            issues.append(WarrantIssue(warrant_id=wid, problem="tendered twice"))
        seen.add(wid)
        if warrant.unit != economics.size_unit:
            issues.append(WarrantIssue(warrant_id=wid, problem=f"weight in {warrant.unit}, contract in "
                                                               f"{economics.size_unit}"))
        else:
            total += warrant.net_weight
        status = RegistryEntitlementStatus(warrant.registry_status)
        if status not in DELIVERABLE_STATUSES:
            issues.append(WarrantIssue(warrant_id=wid, problem=f"status {status.value} cannot be delivered"))
        if spec is not None:
            result = check_eligibility(spec, warrant_candidate(warrant, delivery_day=delivery_day))
            issues.extend(WarrantIssue(warrant_id=wid, problem=r) for r in result.reasons
                          if not r.startswith("origin"))  # origin is rarely on a warrant
        if warrant.rent_paid_to_date is None:
            issues.append(WarrantIssue(warrant_id=wid, problem="rent paid-to date not stated"))
        elif warrant.rent_paid_to_date < delivery_day:
            days = (delivery_day - warrant.rent_paid_to_date).days
            rent.append((wid, days))
            if rent_rate is not None:
                charges.append(DeliveryCharge(label=f"unpaid rent {wid}: {days} days to {delivery_day}",
                                              amount=-(rent_rate * warrant.net_weight * days), source=rent_source))
    tolerance = terms.quantity_tolerance if terms is not None else None
    allowed = expected * tolerance if tolerance is not None else Decimal(0)
    if abs(total - expected) > allowed:
        issues.append(WarrantIssue(warrant_id="*", problem=f"total {total} {economics.size_unit} against "
                                                           f"{expected} ± {allowed}"))
    return WarrantCheck(warrant_ids=tuple(w.warrant_id for w in warrants), total_weight=total,
                        expected_weight=expected, unit=economics.size_unit, rent_unpaid_days=tuple(rent),
                        issues=tuple(issues), rent_charges=tuple(charges))
