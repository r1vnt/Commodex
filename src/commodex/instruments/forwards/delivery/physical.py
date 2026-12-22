"""Generic future physical delivery: a forward's delivery requirement and its recorded outcomes.

:class:`ForwardDeliveryObligation` is the contractual requirement fixed when
the forward is agreed: quantity and tolerance, the permitted window,
location, mechanism, and which steps (nomination, inspection, acceptance)
apply. It never changes. :class:`ForwardDelivery` pairs it with what
external systems later report, recorded through the shared lifecycle
delivery functions, so the original requirement and the physical outcome
can always be compared.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal

from ....core.conventions.delivery import (
    PhysicalDeliveryMechanism,
    SubstitutionConvention,
)
from ....core.conventions.quantity.tolerances import QuantityToleranceRule
from ...base.delivery import CommercialDeliveryTerms
from ...lifecycle.delivery import (
    DeliveryMode,
    DeliveryObligationState,
    InspectionRecord,
    commence_delivery,
    compute_delivery_progress,
    record_discrete_delivery,
)
from ...lifecycle.obligations.types import ObligationStatus
from ...lifecycle.types import LifecycleEvent
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from ..quantities.tolerances import ToleranceBand, tolerance_band
from .nominations import (
    DeliveryNomination,
    NominationDecision,
    NominationRequirement,
    NominationView,
    resolve_delivery_nomination,
)
from .status import ForwardDeliveryStatus, ObligationStatusChange, derive_status
from .windows import DeliveryWindow

__all__ = [
    "ForwardDelivery",
    "ForwardDeliveryObligation",
]


@dataclass(frozen=True, slots=True)
class ForwardDeliveryObligation:
    obligation_id: str
    instrument_id: str
    quantity: QuantityAmount
    window: DeliveryWindow
    location: str
    mechanism: PhysicalDeliveryMechanism = PhysicalDeliveryMechanism.BILATERAL_TITLE_TRANSFER
    mode: DeliveryMode = DeliveryMode.DISCRETE
    grade_id: str | None = None
    tolerance: QuantityToleranceRule | None = None
    terms: CommercialDeliveryTerms | None = None
    nomination: NominationRequirement | None = None
    substitution: SubstitutionConvention | None = None
    inspection_required: bool = False
    acceptance_required: bool = False
    partial_permitted: bool = True
    linked_obligations: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "obligation_id", _text(self.obligation_id, "obligation_id"))
        object.__setattr__(self, "instrument_id", _text(self.instrument_id, "instrument_id"))
        if not isinstance(self.quantity, QuantityAmount) or self.quantity.magnitude <= 0:
            raise ForwardValidationError("A delivery obligation needs a positive QuantityAmount")
        if not isinstance(self.window, DeliveryWindow):
            raise ForwardValidationError("A delivery obligation needs a DeliveryWindow")
        object.__setattr__(self, "location", _text(self.location, "location"))
        object.__setattr__(self, "mechanism", PhysicalDeliveryMechanism(self.mechanism))
        object.__setattr__(self, "mode", DeliveryMode(self.mode))
        tolerance_band(self.quantity, self.tolerance)
        if self.terms is not None and not isinstance(self.terms, CommercialDeliveryTerms):
            raise ForwardValidationError("terms must be CommercialDeliveryTerms")
        if self.nomination is not None and not isinstance(self.nomination, NominationRequirement):
            raise ForwardValidationError("nomination must be a NominationRequirement")
        if self.substitution is not None and not isinstance(self.substitution, SubstitutionConvention):
            raise ForwardValidationError("substitution must be a SubstitutionConvention")
        object.__setattr__(self, "linked_obligations",
                           tuple(_text(ref, "linked obligation") for ref in self.linked_obligations))

    @property
    def band(self) -> ToleranceBand:
        return tolerance_band(self.quantity, self.tolerance)

    @property
    def eligible_locations(self) -> tuple[str, ...]:
        """The contract location and every approved substitute location."""
        extra = ()
        if self.substitution is not None:
            extra = tuple(o.location_id for o in self.substitution.permitted_options if o.location_id)
        return tuple(dict.fromkeys((self.location, *extra)))

    def lifecycle_state(self) -> DeliveryObligationState:
        """A fresh shared lifecycle state for this obligation."""
        return DeliveryObligationState(
            obligation_id=self.obligation_id, instrument_id=self.instrument_id,
            contracted_quantity=self.quantity.magnitude, quantity_unit=self.quantity.unit, mode=self.mode,
            mechanism=self.mechanism, delivery_locations=self.eligible_locations,
            first_delivery_date=self.window.start.date(), last_delivery_date=self.window.end.date(),
        )


@dataclass(frozen=True, slots=True)
class ForwardDelivery:
    """An obligation plus the outcomes recorded against it, oldest first."""

    obligation: ForwardDeliveryObligation
    state: DeliveryObligationState
    nominations: tuple[DeliveryNomination, ...] = ()
    decisions: tuple[NominationDecision, ...] = ()
    inspections: tuple[InspectionRecord, ...] = ()
    status_changes: tuple[ObligationStatusChange, ...] = ()
    events: tuple[LifecycleEvent, ...] = ()

    @classmethod
    def open(cls, obligation: ForwardDeliveryObligation) -> ForwardDelivery:
        return cls(obligation, obligation.lifecycle_state())

    # -- views -------------------------------------------------------------

    def _amount(self, value) -> QuantityAmount:
        return QuantityAmount(value or Decimal(0), self.obligation.quantity.unit)

    @property
    def delivered(self) -> QuantityAmount:
        return self._amount(compute_delivery_progress(self.state).cumulative_delivered)

    @property
    def accepted(self) -> QuantityAmount:
        return self._amount(compute_delivery_progress(self.state).cumulative_accepted)

    @property
    def rejected(self) -> QuantityAmount:
        return self._amount(compute_delivery_progress(self.state).cumulative_rejected)

    @property
    def inspection_passed(self) -> bool:
        return bool(self.inspections) and self.inspections[-1].passed

    def nomination_view(self, *, as_of: datetime | None = None) -> NominationView:
        if self.obligation.nomination is None:
            raise ForwardValidationError("This obligation needs no nomination")
        as_of = as_of or max((n.submitted_at for n in self.nominations), default=self.obligation.window.start)
        return resolve_delivery_nomination(self.obligation.nomination, self.nominations, self.decisions,
                                           window=self.obligation.window, as_of=as_of, band=self.obligation.band,
                                           locations=self.obligation.eligible_locations)

    def status(self, *, as_of: datetime | None = None) -> ForwardDeliveryStatus:
        return derive_status(self, as_of=as_of)

    @property
    def obligation_status(self) -> ObligationStatus | None:
        return self.status_changes[-1].status if self.status_changes else None

    # -- recording ---------------------------------------------------------

    def _closed(self) -> None:
        current = self.obligation_status
        if current is not None and current.resolved:
            raise ForwardValidationError(f"Obligation {self.obligation.obligation_id} is already {current.value}")

    def applied(self, result) -> ForwardDelivery:
        """A copy with a lifecycle ``DeliveryActionResult`` applied."""
        return replace(self, state=result.state, events=(*self.events, result.event))

    def with_event(self, event: LifecycleEvent) -> ForwardDelivery:
        return replace(self, events=(*self.events, event))

    def with_nomination(self, nomination: DeliveryNomination) -> ForwardDelivery:
        self._closed()
        if nomination.obligation_id != self.obligation.obligation_id:
            raise ForwardValidationError("The nomination is for another obligation")
        if any(n.nomination_id == nomination.nomination_id for n in self.nominations):
            raise ForwardValidationError(f"Nomination {nomination.nomination_id} is already recorded")
        return replace(self, nominations=(*self.nominations, nomination))

    def with_decision(self, decision: NominationDecision) -> ForwardDelivery:
        if not any(n.nomination_id == decision.nomination_id for n in self.nominations):
            raise ForwardValidationError(f"No nomination {decision.nomination_id} to decide on")
        return replace(self, decisions=(*self.decisions, decision))

    def with_inspection(self, inspection: InspectionRecord, event: LifecycleEvent) -> ForwardDelivery:
        return replace(self, inspections=(*self.inspections, inspection), events=(*self.events, event))

    def with_status_change(self, change: ObligationStatusChange) -> ForwardDelivery:
        self._closed()
        if not isinstance(change, ObligationStatusChange):
            raise ForwardValidationError("Expected an ObligationStatusChange")
        if self.status_changes and change.at < self.status_changes[-1].at:
            raise ForwardValidationError("Status changes must be recorded in time order")
        return replace(self, status_changes=(*self.status_changes, change))

    def commence(self, *, started_at: datetime, source_id: str) -> ForwardDelivery:
        self._closed()
        return self.applied(commence_delivery(self.state, started_at=started_at, source_id=source_id))

    def record_delivery(self, *, delivery_id: str, quantity: QuantityAmount, delivered_at: datetime, source_id: str,
                        location: str | None = None, grade_id: str | None = None,
                        document_references: tuple[str, ...] = ()) -> ForwardDelivery:
        """Record a physical delivery reported by an external system (terminal, operator, carrier)."""
        self._closed()
        if not isinstance(quantity, QuantityAmount):
            raise ForwardValidationError("Delivered quantity must be a QuantityAmount")
        location = location or self.obligation.location
        if location not in self.obligation.eligible_locations:
            raise ForwardValidationError(f"{location} is not an eligible delivery location")
        quantity = quantity.to(self.obligation.quantity.unit)
        result = record_discrete_delivery(
            self.state, delivery_id=delivery_id, quantity=quantity.magnitude, quantity_unit=quantity.unit,
            delivered_at=delivered_at, delivery_location=location, source_id=source_id,
            mechanism=self.obligation.mechanism, grade_id=grade_id or self.obligation.grade_id,
            document_references=tuple(document_references), allow_partial=self.obligation.partial_permitted,
        )
        return self.applied(result)
