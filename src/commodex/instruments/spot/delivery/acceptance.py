"""Apply explicitly supplied acceptance decisions to a single delivered record."""

from dataclasses import dataclass, replace
from decimal import Decimal
from enum import StrEnum

from ...cashflows.money import _exact_decimal
from ...lifecycle.delivery import DeliveryActionResult, DeliveryObligationState, accept_delivery, reject_delivery
from ...lifecycle.enums import LifecycleEventStatus
from ...lifecycle.types import LifecycleEvent
from ...specifications.identifiers import _text
from ..exceptions import MissingSpotInputError, SpotValidationError
from .inspection import InspectionEvidence


class AcceptanceOutcome(StrEnum):
    ACCEPT = "accept"
    CONDITIONAL = "conditional"
    OFF_SPEC = "off_spec"
    PARTIAL_REJECTION = "partial_rejection"
    REJECT = "reject"
    DISPUTED = "disputed"


@dataclass(frozen=True, slots=True, kw_only=True)
class AcceptanceDecision:
    criteria_reference: str
    outcome: AcceptanceOutcome
    reason: str
    condition_reference: str | None = None
    rejected_quantity: Decimal | None = None
    unit_price_deduction: Decimal | None = None
    replacement_reference: str | None = None

    def __post_init__(self):
        outcome = AcceptanceOutcome(self.outcome)
        object.__setattr__(self, "outcome", outcome)
        for name in ("criteria_reference", "reason", "condition_reference", "replacement_reference"):
            if name in ("criteria_reference", "reason") or getattr(self, name) is not None:
                object.__setattr__(self, name, _text(getattr(self, name), name))
        if (outcome == AcceptanceOutcome.CONDITIONAL) != (self.condition_reference is not None):
            raise SpotValidationError("Conditional acceptance requires its own condition")
        if (outcome == AcceptanceOutcome.PARTIAL_REJECTION) != (self.rejected_quantity is not None):
            raise SpotValidationError("Specify a rejected quantity only for partial rejection")
        for name in ("rejected_quantity", "unit_price_deduction"):
            if getattr(self, name) is not None:
                value = _exact_decimal(getattr(self, name), name)
                if value <= 0:
                    raise SpotValidationError(f"{name} must be positive")
                object.__setattr__(self, name, value)
        if self.unit_price_deduction and outcome not in (
            AcceptanceOutcome.ACCEPT, AcceptanceOutcome.OFF_SPEC, AcceptanceOutcome.PARTIAL_REJECTION
        ):
            raise SpotValidationError("Deductions require accepted goods")

    @property
    def price_adjustment(self):
        from ..pricing.quality_adjustments import quality_adjustment

        if self.unit_price_deduction is not None:
            return quality_adjustment(-self.unit_price_deduction, self.criteria_reference)
        return None


def apply_acceptance(state: DeliveryObligationState, evidence: InspectionEvidence,
                     decision: AcceptanceDecision, *, decided_at, party_id, source_id) -> DeliveryActionResult:
    inspection = evidence.inspection
    record = next((r for r in state.active_records() if r.delivery_id == inspection.delivery_id), None)
    if record is None or inspection.instrument_id != state.instrument_id:
        raise SpotValidationError("Inspection does not match an obligation record")
    outcome = decision.outcome
    criteria = state.metadata.attributes.get("acceptance_condition") if state.metadata else None
    if criteria and criteria != decision.criteria_reference:
        raise SpotValidationError("Acceptance criteria conflict with the allocated instalment")
    if evidence.dispute_reference and outcome != AcceptanceOutcome.DISPUTED:
        raise SpotValidationError("Resolve the inspection dispute first")
    if outcome == AcceptanceOutcome.DISPUTED and not evidence.dispute_reference:
        raise MissingSpotInputError("Missing dispute reference")
    if not inspection.passed and outcome == AcceptanceOutcome.ACCEPT:
        raise SpotValidationError("Explicit off-specification acceptance required")
    payload = dict(
        delivery_id=str(record.delivery_id), inspection_id=inspection.inspection_id,
        criteria=decision.criteria_reference, outcome=outcome.value, reason=decision.reason,
        condition=decision.condition_reference, dispute=evidence.dispute_reference,
        replacement=decision.replacement_reference, unit_price_deduction=decision.unit_price_deduction,
        sampling_records=evidence.sampling_records, quantity_certificate=evidence.quantity_certificate,
        quality_certificate=evidence.quality_certificate, assays=tuple(a.assay_id for a in evidence.assays),
    )
    if outcome in (AcceptanceOutcome.CONDITIONAL, AcceptanceOutcome.DISPUTED):
        status = (LifecycleEventStatus.DISPUTED if evidence.dispute_reference else LifecycleEventStatus.PENDING)
        event = LifecycleEvent(
            event_id=f"{state.obligation_id}.{inspection.inspection_id}.{outcome.value}",
            instrument_id=state.instrument_id, event_type="delivery_acceptance", status=status,
            occurred_at=decided_at, payload={**payload, "obligation_id": state.obligation_id,
                                             "source_id": _text(source_id, "source"), "party": _text(party_id, "party")},
        )
        return DeliveryActionResult(state=state, event=event)
    if record.accepted_quantity is not None or record.rejected_quantity:
        raise SpotValidationError("Correct the existing decision before redetermination")
    inputs = dict(delivery_id=record.delivery_id, source_id=source_id, quantity_unit=record.quantity_unit)
    if outcome in (AcceptanceOutcome.REJECT, AcceptanceOutcome.PARTIAL_REJECTION):
        if decision.rejected_quantity and decision.rejected_quantity >= record.quantity:
            raise SpotValidationError("Partial rejection must leave an accepted balance")
        action = reject_delivery(state, rejected_at=decided_at, rejected_by=party_id,
                                 reason=decision.reason, rejected_quantity=decision.rejected_quantity, **inputs)
    else:
        action = accept_delivery(state, accepted_at=decided_at, accepted_by=party_id, **inputs)
    return replace(action, event=replace(action.event, payload={**action.event.payload, **payload}))
