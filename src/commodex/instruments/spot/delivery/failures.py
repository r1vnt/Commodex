"""Translate supplied failure evidence and contractual remedies into downstream records."""

from dataclasses import dataclass, replace
from enum import StrEnum

from ...cashflows.base import CashFlow
from ...cashflows.charges.penalties import PenaltySpec, build_penalty_cashflow
from ...cashflows.enums import CashFlowDirection
from ...lifecycle.delivery import DeliveryObligationState
from ...lifecycle.enums import LifecycleEventStatus
from ...lifecycle.types import LifecycleEvent
from ...payoffs.results.monetary import MonetaryResultComponent
from ...specifications.identifiers import _text
from ..exceptions import SpotValidationError


class DeliveryFailure(StrEnum):
    NON_DELIVERY = "non_delivery"
    LATE_DELIVERY = "late_delivery"
    PARTIAL_DELIVERY = "partial_delivery"
    SHORT_DELIVERY = "short_delivery"
    EXCESS_DELIVERY = "excess_delivery"
    WRONG_GRADE = "wrong_grade"
    INCORRECT_LOCATION = "incorrect_location"
    FAILED_INSPECTION = "failed_inspection"
    MISSING_DOCUMENTATION = "missing_documentation"
    TRANSPORT_INTERRUPTION = "transport_interruption"
    FORCE_MAJEURE_DECLARATION = "force_majeure_declaration"
    CANCELLATION = "cancellation"
    FAILED_REGISTRY_TRANSFER = "failed_registry_transfer"


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryRemedy:
    rule_id: str
    failure: DeliveryFailure
    obligation_id: str
    action: str
    penalty: PenaltySpec | None = None
    replacement_obligation_id: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "failure", DeliveryFailure(self.failure))
        for name in ("rule_id", "obligation_id", "action", "replacement_obligation_id"):
            if name != "replacement_obligation_id" or self.replacement_obligation_id is not None:
                object.__setattr__(self, name, _text(getattr(self, name), name))
        if self.replacement_obligation_id == self.obligation_id:
            raise SpotValidationError("Replacement requires a distinct obligation")
        if self.penalty is not None and not isinstance(self.penalty, PenaltySpec):
            raise TypeError("Supply contractual penalty terms")


@dataclass(frozen=True, slots=True)
class DeliveryFailureResult:
    event: LifecycleEvent
    payoff: MonetaryResultComponent | None
    cashflow: CashFlow | None


def record_delivery_failure(state: DeliveryObligationState, *, failure: DeliveryFailure,
                            event_id: str, occurred_at, evidence_reference: str,
                            remedy: DeliveryRemedy | None = None, perspective_party=None) -> DeliveryFailureResult:
    """Record the fact only unless an applicable rule is supplied. Never discharge the obligation."""
    kind = DeliveryFailure(failure)
    evidence = _text(evidence_reference, "evidence")
    if remedy and (remedy.failure != kind or remedy.obligation_id != state.obligation_id):
        raise SpotValidationError("Remedy does not apply to this failure and obligation")
    flow = payoff = None
    if remedy and remedy.penalty:
        spec = remedy.penalty
        if (spec.instrument_id != state.instrument_id or spec.obligation_id not in (None, state.obligation_id)
                or spec.breach_reference not in (None, evidence)):
            raise SpotValidationError("Penalty does not match the reported failure")
        result = build_penalty_cashflow(
            replace(spec, obligation_id=state.obligation_id, breach_reference=evidence),
            perspective_party=perspective_party,
        )
        flow = result.cashflow
        amount = result.evaluation.final_amount
        if amount is not None:
            payoff = MonetaryResultComponent(
                component_id=str(flow.cashflow_id), currency=str(flow.currency),
                amount=-amount if flow.direction == CashFlowDirection.PAY else amount,
                settlement_event_reference=event_id,
            )
    event = LifecycleEvent(
        event_id=event_id, instrument_id=state.instrument_id, event_type="delivery_failure",
        status=LifecycleEventStatus.OCCURRED, occurred_at=occurred_at,
        rule_id=remedy.rule_id if remedy else None, specification_version=state.specification_version,
        payload={"obligation_id": state.obligation_id, "failure": kind.value, "evidence": evidence,
                 "action": remedy.action if remedy else None,
                 "replacement_obligation_id": remedy.replacement_obligation_id if remedy else None,
                 "cashflow_id": str(flow.cashflow_id) if flow else None},
    )
    return DeliveryFailureResult(event, payoff, flow)
