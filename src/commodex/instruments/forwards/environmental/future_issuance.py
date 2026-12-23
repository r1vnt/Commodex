"""Issuance, transfer and invalidation tracking for environmental forwards (section 18.3).

The commitment, expected issuance, confirmed issuance and the quantity
actually transferred are kept apart. All of them except the commitment come
from supplied records:

* :class:`ExpectedIssuance` -- a forecast from the project or registry. It is
  reported but never counted as issued or deliverable.
* :class:`IssuanceRecord` -- issuance reported by the registry or a
  verification system; only ``confirmed`` records count.
  :func:`issuance_from_observation` builds one from the observables layer's
  :class:`~...observables.entitlements.EntitlementIssuanceObservation`.
* :class:`TransferRecord`, :class:`InvalidationRecord`,
  :class:`ReplacementRecord`, :class:`RetirementRecord`,
  :class:`ConditionRecord` and :class:`ProductionRecord`.

:func:`environmental_position` combines them as of a date into an
:class:`EnvironmentalPosition`.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum
from fractions import Fraction

from ...cashflows.money import Money
from ...observables.entitlements import EntitlementIssuanceObservation
from ...observables.enums import ObservationStatus
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import (
    CertificateBatch,
    EnvironmentalForward,
    ForwardSource,
    MinimumIssuanceOutcome,
    PartialIssuanceRule,
    RetirementKind,
    VerificationStatus,
)

__all__ = [
    "ConditionRecord",
    "DeliveryStatus",
    "EnvironmentalPosition",
    "ExpectedIssuance",
    "InvalidationRecord",
    "IssuanceRecord",
    "ProductionRecord",
    "ReplacementRecord",
    "RetirementRecord",
    "TransferRecord",
    "environmental_position",
    "issuance_from_observation",
]


def _date(value, name):
    if not isinstance(value, date):
        raise ForwardValidationError(f"{name} must be a date")
    return value


def _positive(value, name):
    if not isinstance(value, QuantityAmount) or value.magnitude <= 0:
        raise ForwardValidationError(f"{name} must be a positive QuantityAmount")
    return value


@dataclass(frozen=True, slots=True, kw_only=True)
class ExpectedIssuance:
    record_id: str
    quantity: QuantityAmount
    expected_on: date
    source: str

    def __post_init__(self):
        object.__setattr__(self, "record_id", _text(self.record_id, "record_id"))
        _positive(self.quantity, "expected quantity")
        _date(self.expected_on, "expected_on")
        object.__setattr__(self, "source", _text(self.source, "source"))


@dataclass(frozen=True, slots=True, kw_only=True)
class IssuanceRecord:
    """Reported issuance of ``batch``; ``confirmed`` is False for provisional reports."""

    record_id: str
    batch: CertificateBatch
    reported_on: date
    confirmed: bool
    source: str

    def __post_init__(self):
        object.__setattr__(self, "record_id", _text(self.record_id, "record_id"))
        if not isinstance(self.batch, CertificateBatch):
            raise ForwardValidationError("Expected a certificate batch")
        _date(self.reported_on, "reported_on")
        object.__setattr__(self, "source", _text(self.source, "source"))
        if self.confirmed and self.batch.issued_on is None:
            raise ForwardValidationError("Confirmed issuance needs an issue date on the batch")


def issuance_from_observation(observation: EntitlementIssuanceObservation, *, programme_id: str,
                              project_id: str | None = None, methodology: str | None = None,
                              verification: VerificationStatus | str | None = None,
                              compliance_period: str | None = None, attributes=None) -> IssuanceRecord:
    """An issuance record from an externally supplied registry observation.

    Only a FINAL or CORRECTED observation is confirmed; preliminary,
    provisional and withdrawn reports are not. The vintage is the observation's
    vintage year; facts the observation does not carry are supplied here.
    """
    if not isinstance(observation, EntitlementIssuanceObservation):
        raise ForwardValidationError("Expected an entitlement issuance observation")
    if observation.vintage_year is None:
        raise ForwardValidationError("The issuance observation has no vintage year")
    issued = observation.issued_at.date()
    batch = CertificateBatch(
        batch_id=observation.entitlement_reference, programme_id=programme_id,
        registry_id=observation.registry_reference, quantity=QuantityAmount(observation.issued_quantity,
                                                                            observation.unit),
        vintage=observation.vintage_year, project_id=project_id, methodology=methodology, verification=verification,
        compliance_period=compliance_period, serial_range=observation.serial_number_range, issued_on=issued,
        attributes=attributes or {},
    )
    confirmed = ObservationStatus(observation.status) in (ObservationStatus.FINAL, ObservationStatus.CORRECTED)
    reported = (observation.published_at or observation.issued_at).date()
    return IssuanceRecord(record_id=observation.issuance_id, batch=batch, reported_on=reported, confirmed=confirmed,
                          source=observation.source_reference or observation.registry_reference)


@dataclass(frozen=True, slots=True, kw_only=True)
class TransferRecord:
    """Units of ``batch`` transferred to the buyer's registry account."""

    record_id: str
    batch: CertificateBatch
    quantity: QuantityAmount
    transferred_on: date
    registry_reference: str

    def __post_init__(self):
        object.__setattr__(self, "record_id", _text(self.record_id, "record_id"))
        if not isinstance(self.batch, CertificateBatch):
            raise ForwardValidationError("Expected a certificate batch")
        _positive(self.quantity, "transferred quantity")
        if self.quantity.unit != self.batch.quantity.unit or self.quantity.exact > self.batch.quantity.exact:
            raise ForwardValidationError("A transfer cannot exceed its batch")
        _date(self.transferred_on, "transferred_on")
        object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry reference"))


@dataclass(frozen=True, slots=True, kw_only=True)
class InvalidationRecord:
    """Delivered units of ``batch_id`` invalidated (reversal, buffer call, registry correction)."""

    record_id: str
    batch_id: str
    quantity: QuantityAmount
    invalidated_on: date
    reason: str

    def __post_init__(self):
        for name in ("record_id", "batch_id", "reason"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        _positive(self.quantity, "invalidated quantity")
        _date(self.invalidated_on, "invalidated_on")


@dataclass(frozen=True, slots=True, kw_only=True)
class ReplacementRecord:
    """Replacement units transferred for an invalidation."""

    record_id: str
    invalidation_id: str
    transfer: TransferRecord

    def __post_init__(self):
        object.__setattr__(self, "record_id", _text(self.record_id, "record_id"))
        object.__setattr__(self, "invalidation_id", _text(self.invalidation_id, "invalidation_id"))
        if not isinstance(self.transfer, TransferRecord):
            raise ForwardValidationError("A replacement is recorded as a transfer")


@dataclass(frozen=True, slots=True, kw_only=True)
class RetirementRecord:
    record_id: str
    batch_id: str
    quantity: QuantityAmount
    kind: RetirementKind
    retired_on: date
    registry_reference: str
    beneficiary: str | None = None

    def __post_init__(self):
        for name in ("record_id", "batch_id", "registry_reference"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        _positive(self.quantity, "retired quantity")
        object.__setattr__(self, "kind", RetirementKind(self.kind))
        _date(self.retired_on, "retired_on")
        if self.beneficiary is not None:
            object.__setattr__(self, "beneficiary", _text(self.beneficiary, "beneficiary"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ConditionRecord:
    """An externally determined outcome of one contractual condition."""

    condition: str
    satisfied: bool
    recorded_on: date
    source: str

    def __post_init__(self):
        object.__setattr__(self, "condition", _text(self.condition, "condition"))
        _date(self.recorded_on, "recorded_on")
        object.__setattr__(self, "source", _text(self.source, "source"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ProductionRecord:
    """Eligible production (generation, fuel volume, biomethane) for a production-linked forward."""

    record_id: str
    quantity: QuantityAmount
    period_end: date
    facility: str

    def __post_init__(self):
        object.__setattr__(self, "record_id", _text(self.record_id, "record_id"))
        if not isinstance(self.quantity, QuantityAmount) or self.quantity.magnitude < 0:
            raise ForwardValidationError("Production must be a non-negative QuantityAmount")
        _date(self.period_end, "period_end")
        object.__setattr__(self, "facility", _text(self.facility, "facility"))


class DeliveryStatus(StrEnum):
    AWAITING_CONDITIONS = "awaiting_conditions"
    CONDITION_FAILED = "condition_failed"
    AWAITING_ISSUANCE = "awaiting_issuance"
    PARTIALLY_ISSUED = "partially_issued"
    ISSUED = "issued"
    ISSUANCE_FAILED = "issuance_failed"
    AWAITING_TRANSFER = "awaiting_transfer"
    PARTIALLY_TRANSFERRED = "partially_transferred"
    DELIVERED = "delivered"
    SHORTFALL = "shortfall"


@dataclass(frozen=True, slots=True)
class EnvironmentalPosition:
    """Where a forward stands. ``committed`` is the contract; the rest come from records.

    ``obligation`` is what must be delivered after the partial-issuance rule,
    the production link or a failed condition; ``released`` is what partial
    issuance removed from it. ``shortfall`` is what the seller failed to
    deliver (including the whole undelivered commitment on a seller default). ``deliverable_now`` counts only
    confirmed, eligible units not yet transferred.
    """

    status: DeliveryStatus
    committed: QuantityAmount
    obligation: QuantityAmount
    expected_issuance: QuantityAmount
    reported_issuance: QuantityAmount
    confirmed_issuance: QuantityAmount
    transferred: QuantityAmount
    invalidated_unreplaced: QuantityAmount
    replacement_overdue: QuantityAmount
    delivered: QuantityAmount
    outstanding: QuantityAmount
    deliverable_now: QuantityAmount
    shortfall: QuantityAmount
    released: QuantityAmount
    compensation: Money | None
    retirement_outstanding: QuantityAmount | None
    rejected: dict[str, tuple[str, ...]]
    notes: tuple[str, ...]


def _sum(values, unit) -> Fraction:
    total = Fraction(0)
    for value in values:
        total += value.exact if value.unit == unit else value.to(unit).exact
    return total


def environmental_position(forward: EnvironmentalForward, *, as_of: date,
                           expected: Iterable[ExpectedIssuance] = (), issuances: Iterable[IssuanceRecord] = (),
                           transfers: Iterable[TransferRecord] = (), invalidations: Iterable[InvalidationRecord] = (),
                           replacements: Iterable[ReplacementRecord] = (), retirements: Iterable[RetirementRecord] = (),
                           conditions: Iterable[ConditionRecord] = (), production: Iterable[ProductionRecord] = (),
                           replacement_price=None) -> EnvironmentalPosition:
    """The forward's position from records dated on or before ``as_of``."""
    if not isinstance(forward, EnvironmentalForward):
        raise ForwardValidationError("Expected an environmental forward")
    _date(as_of, "as_of")
    committed = forward.committed
    unit = committed.unit

    def q(value: Fraction) -> QuantityAmount:
        return QuantityAmount.from_fraction(value, unit)

    notes, rejected = [], {}

    def eligible(batch: CertificateBatch) -> bool:
        problems = forward.batch_problems(batch)
        if problems:
            rejected[batch.batch_id] = problems
        return not problems

    # Conditions.
    status = None
    obligation = committed.exact
    if forward.source is ForwardSource.CONDITIONAL:
        outcome = {c.condition: c.satisfied for c in conditions if c.recorded_on <= as_of}
        if stray := set(outcome) - set(forward.conditions):
            raise ForwardValidationError(f"Records for unknown conditions {sorted(stray)}")
        if any(v is False for v in outcome.values()):
            status, obligation = DeliveryStatus.CONDITION_FAILED, Fraction(0)
            notes.append(f"failed conditions {sorted(k for k, v in outcome.items() if v is False)}")
        elif set(forward.conditions) - set(outcome):
            pending = sorted(set(forward.conditions) - set(outcome))
            if as_of > forward.condition_deadline:
                status, obligation = DeliveryStatus.CONDITION_FAILED, Fraction(0)
                notes.append(f"conditions {pending} not met by {forward.condition_deadline}")
            else:
                status = DeliveryStatus.AWAITING_CONDITIONS
                notes.append(f"awaiting conditions {pending}")

    # Production link.
    if forward.source is ForwardSource.PRODUCTION_LINKED:
        produced = _sum((p.quantity for p in production if p.period_end <= as_of), unit)
        obligation = min(obligation, produced * Fraction(forward.production_share))
        notes.append(f"production-linked obligation so far {q(obligation).magnitude} {unit}")

    # Issuance.
    expected_total = _sum((e.quantity for e in expected), unit)
    reported = [i for i in issuances if i.reported_on <= as_of]
    confirmed_records = [i for i in reported if i.confirmed and eligible(i.batch)]
    confirmed = _sum((i.batch.quantity for i in confirmed_records), unit)
    unconfirmed = _sum((i.batch.quantity for i in reported if not i.confirmed), unit)
    released = Fraction(0)
    defaulted = False
    issuance_closed = forward.expected_issuance_end is not None and as_of > forward.expected_issuance_end
    tracks_issuance = forward.source in (ForwardSource.FUTURE_ISSUANCE, ForwardSource.PRODUCTION_LINKED)
    if tracks_issuance and issuance_closed and status is None and confirmed < obligation:
        minimum = forward.minimum_issued
        if minimum is not None and confirmed < _sum([minimum], unit):
            defaulted = forward.below_minimum is MinimumIssuanceOutcome.SELLER_DEFAULT
            status, obligation = DeliveryStatus.ISSUANCE_FAILED, Fraction(0)
            notes.append(f"confirmed issuance {q(confirmed).magnitude} is below the minimum {minimum.magnitude}"
                         + ("; treated as seller default" if defaulted else "; obligation released"))
        elif forward.partial_issuance is PartialIssuanceRule.DELIVER_ISSUED:
            notes.append(f"partial issuance: obligation reduced from {q(obligation).magnitude} to "
                         f"{q(confirmed).magnitude}")
            released = obligation - confirmed
            obligation = confirmed
        else:
            notes.append("partial issuance: the seller must replace the unissued units")

    # Transfers.
    by_batch = defaultdict(Fraction)
    transferred = Fraction(0)
    issued_ids = {i.batch.batch_id for i in confirmed_records}
    for record in transfers:
        if record.transferred_on > as_of:
            continue
        problems = list(forward.batch_problems(record.batch))
        if not forward.transfer_start <= record.transferred_on <= forward.transfer_end:
            problems.append(f"transfer on {record.transferred_on} is outside the transfer period")
        if record.batch.issued_on is None or record.batch.issued_on > record.transferred_on:
            problems.append("units were not issued when transferred")
        if problems:
            rejected[record.record_id] = tuple(problems)
            continue
        amount = _sum([record.quantity], unit)
        by_batch[record.batch.batch_id] += amount
        transferred += amount

    # Invalidations and replacements.
    replaced_by = defaultdict(Fraction)
    for record in replacements:
        transfer = record.transfer
        if transfer.transferred_on > as_of:
            continue
        problems = forward.batch_problems(transfer.batch)
        if problems:
            rejected[record.record_id] = problems
            continue
        replaced_by[record.invalidation_id] += _sum([transfer.quantity], unit)
    unreplaced = overdue = Fraction(0)
    invalidated_by_batch = defaultdict(Fraction)
    for record in invalidations:
        if record.invalidated_on > as_of:
            continue
        amount = _sum([record.quantity], unit)
        invalidated_by_batch[record.batch_id] += amount
        if invalidated_by_batch[record.batch_id] > by_batch.get(record.batch_id, Fraction(0)):
            raise ForwardValidationError(f"Invalidation {record.record_id} exceeds the units delivered from "
                                         f"{record.batch_id}")
        open_amount = max(amount - replaced_by.get(record.record_id, Fraction(0)), Fraction(0))
        unreplaced += open_amount
        if open_amount and forward.replacement_days is not None and \
                as_of > record.invalidated_on + timedelta(days=forward.replacement_days):
            overdue += open_amount
    replaced = sum(replaced_by.values(), Fraction(0))
    delivered = transferred - sum(invalidated_by_batch.values(), Fraction(0)) + replaced
    outstanding = max(obligation - delivered, Fraction(0))

    available = confirmed - sum((by_batch.get(b, Fraction(0)) for b in issued_ids), Fraction(0))
    if forward.source is ForwardSource.EXISTING_UNITS:
        deliverable = outstanding
    elif status in (DeliveryStatus.CONDITION_FAILED, DeliveryStatus.ISSUANCE_FAILED,
                    DeliveryStatus.AWAITING_CONDITIONS):
        deliverable = Fraction(0)
    elif forward.source is ForwardSource.CONDITIONAL:
        deliverable = outstanding
    else:
        deliverable = min(outstanding, max(available, Fraction(0)))

    transfer_closed = as_of > forward.transfer_end
    shortfall = outstanding if transfer_closed else Fraction(0)
    shortfall += overdue if not transfer_closed else Fraction(0)
    if defaulted:
        shortfall += max(committed.exact - delivered, Fraction(0))
    compensable = shortfall + (released if forward.compensate_released else Fraction(0))
    compensation = None
    if compensable and forward.compensation is not None:
        compensation = forward.compensation.amount(q(compensable), currency=forward.instrument.pricing_terms.currency,
                                                   replacement_price=replacement_price)

    retirement_outstanding = None
    if forward.retirement is not None:
        retired = _sum((r.quantity for r in retirements
                        if r.retired_on <= as_of and r.kind is forward.retirement.kind), unit)
        retirement_outstanding = q(max(delivered - retired, Fraction(0)))
        if forward.retirement.deadline and as_of > forward.retirement.deadline and retirement_outstanding.exact:
            notes.append(f"{retirement_outstanding.magnitude} {unit} not {forward.retirement.kind.value} "
                         f"by {forward.retirement.deadline}")

    if status is None:
        if obligation and not outstanding:
            status = DeliveryStatus.DELIVERED
        elif transfer_closed and outstanding:
            status = DeliveryStatus.SHORTFALL
        elif delivered > 0:
            status = DeliveryStatus.PARTIALLY_TRANSFERRED
        elif tracks_issuance:
            status = (DeliveryStatus.AWAITING_ISSUANCE if confirmed == 0 else
                      DeliveryStatus.ISSUED if confirmed >= obligation else DeliveryStatus.PARTIALLY_ISSUED)
        else:
            status = DeliveryStatus.AWAITING_TRANSFER
    if overdue:
        notes.append(f"{q(overdue).magnitude} {unit} of invalidated units not replaced in time")

    return EnvironmentalPosition(
        status=status, committed=committed, obligation=q(obligation), expected_issuance=q(expected_total),
        reported_issuance=q(unconfirmed), confirmed_issuance=q(confirmed), transferred=q(transferred),
        invalidated_unreplaced=q(unreplaced), replacement_overdue=q(overdue), delivered=q(delivered),
        outstanding=q(outstanding), deliverable_now=q(deliverable), shortfall=q(shortfall), released=q(released),
        compensation=compensation, retirement_outstanding=retirement_outstanding, rejected=rejected,
        notes=tuple(notes),
    )
