"""Forward-specific lifecycle event definitions on top of the instrument-wide lifecycle machinery.

Every forward event is an ordinary :class:`~commodex.instruments.lifecycle.types.LifecycleEvent`.
Where the shared catalogue already has the right event type (contract
formation, nomination, price determination, novation, maturity…) the forward
event uses it, so schedules, state machines and history treat it like any
other event; the forward name is kept in the payload under ``forward_event``.
Forward-only events (confirmation, elections, loading…) use their own type
name in the shared lifecycle category they belong to.

Some shared types sound right but mean something else and are deliberately
not reused: ``ASSIGNMENT`` is option assignment, and ``DISCHARGE`` is an
obligation being discharged, not a cargo being unloaded.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from ...lifecycle.enums import LifecycleEventCategory as Cat
from ...lifecycle.enums import LifecycleEventStatus
from ...lifecycle.enums import LifecycleEventType as Base
from ...lifecycle.types import LifecycleEvent
from ..exceptions import ForwardValidationError

__all__ = [
    "FORWARD_EVENT_DEFINITIONS",
    "ForwardEventCategory",
    "ForwardEventDefinition",
    "ForwardEventType",
    "forward_event",
    "forward_event_type",
    "is_forward_event",
]


class ForwardEventCategory(StrEnum):
    INITIATION = "initiation"
    SCHEDULING = "scheduling"
    PRICING = "pricing"
    ELECTIONS = "elections"
    DELIVERY = "delivery"
    AMENDMENTS = "amendments"
    TRANSFER = "transfer"
    EXTENSION = "extension"
    TERMINATION = "termination"
    SETTLEMENT = "settlement"
    MATURITY = "maturity"


class ForwardEventType(StrEnum):
    EXECUTION = "forward_execution"
    CONFIRMATION = "forward_confirmation"
    EFFECTIVE_DATE = "forward_effective_date"
    SCHEDULE_PUBLICATION = "delivery_schedule_publication"
    SCHEDULE_CONFIRMATION = "delivery_schedule_confirmation"
    FIXING_COMMENCEMENT = "fixing_commencement"
    FIXING_COMPLETION = "fixing_completion"
    PRICE_DETERMINATION = "forward_price_determination"
    QUANTITY_ELECTION = "quantity_election"
    TIMING_ELECTION = "timing_election"
    PRICING_ELECTION = "pricing_election"
    DESTINATION_ELECTION = "destination_election"
    NOMINATION = "forward_nomination"
    LOADING = "cargo_loading"
    CARGO_DISCHARGE = "cargo_discharge"
    DELIVERY_ACCEPTANCE = "delivery_acceptance"
    QUANTITY_AMENDMENT = "quantity_amendment"
    PRICE_AMENDMENT = "price_amendment"
    PERIOD_AMENDMENT = "period_amendment"
    TERMS_AMENDMENT = "terms_amendment"
    CONTRACT_ASSIGNMENT = "contract_assignment"
    NOVATION = "forward_novation"
    COUNTERPARTY_CHANGE = "counterparty_change"
    MATURITY_EXTENSION = "maturity_extension"
    DELIVERY_PERIOD_EXTENSION = "delivery_period_extension"
    PARTIAL_TERMINATION = "partial_termination"
    FULL_TERMINATION = "full_termination"
    CANCELLATION = "forward_cancellation"
    PROVISIONAL_PAYMENT = "provisional_payment"
    FINAL_PAYMENT = "final_payment"
    SETTLEMENT_RECONCILIATION = "settlement_reconciliation"
    MATURITY = "forward_maturity"
    OBLIGATION_FULFILMENT = "obligation_fulfilment"


@dataclass(frozen=True, slots=True)
class ForwardEventDefinition:
    """``shared`` is the instrument-wide event type the event is recorded as, when one fits."""

    event_type: ForwardEventType
    category: ForwardEventCategory
    lifecycle_category: Cat
    shared: Base | None = None
    observed: bool = True

    @property
    def recorded_type(self) -> Base | str:
        return self.shared if self.shared is not None else self.event_type.value


_F, _C = ForwardEventType, ForwardEventCategory
_TABLE = (
    (_F.EXECUTION, _C.INITIATION, Cat.CREATION, Base.CONTRACT_FORMATION, True),
    (_F.CONFIRMATION, _C.INITIATION, Cat.CREATION, None, True),
    (_F.EFFECTIVE_DATE, _C.INITIATION, Cat.CREATION, None, False),
    (_F.SCHEDULE_PUBLICATION, _C.SCHEDULING, Cat.DELIVERY, None, True),
    (_F.SCHEDULE_CONFIRMATION, _C.SCHEDULING, Cat.DELIVERY, None, True),
    (_F.FIXING_COMMENCEMENT, _C.PRICING, Cat.PRICING, Base.PRICING_START, False),
    (_F.FIXING_COMPLETION, _C.PRICING, Cat.PRICING, Base.PRICING_END, False),
    (_F.PRICE_DETERMINATION, _C.PRICING, Cat.PRICING, Base.PRICE_DETERMINATION, False),
    (_F.QUANTITY_ELECTION, _C.ELECTIONS, Cat.EXERCISE, None, True),
    (_F.TIMING_ELECTION, _C.ELECTIONS, Cat.EXERCISE, None, True),
    (_F.PRICING_ELECTION, _C.ELECTIONS, Cat.EXERCISE, None, True),
    (_F.DESTINATION_ELECTION, _C.ELECTIONS, Cat.EXERCISE, None, True),
    (_F.NOMINATION, _C.DELIVERY, Cat.NOMINATIONS, Base.NOMINATION, True),
    (_F.LOADING, _C.DELIVERY, Cat.DELIVERY, None, True),
    (_F.CARGO_DISCHARGE, _C.DELIVERY, Cat.DELIVERY, None, True),
    (_F.DELIVERY_ACCEPTANCE, _C.DELIVERY, Cat.DELIVERY, None, True),
    (_F.QUANTITY_AMENDMENT, _C.AMENDMENTS, Cat.AMENDMENTS, Base.AMENDMENT, True),
    (_F.PRICE_AMENDMENT, _C.AMENDMENTS, Cat.AMENDMENTS, Base.AMENDMENT, True),
    (_F.PERIOD_AMENDMENT, _C.AMENDMENTS, Cat.AMENDMENTS, Base.AMENDMENT, True),
    (_F.TERMS_AMENDMENT, _C.AMENDMENTS, Cat.AMENDMENTS, Base.AMENDMENT, True),
    (_F.CONTRACT_ASSIGNMENT, _C.TRANSFER, Cat.AMENDMENTS, None, True),
    (_F.NOVATION, _C.TRANSFER, Cat.AMENDMENTS, Base.NOVATION, True),
    (_F.COUNTERPARTY_CHANGE, _C.TRANSFER, Cat.AMENDMENTS, None, True),
    (_F.MATURITY_EXTENSION, _C.EXTENSION, Cat.AMENDMENTS, Base.ROLL_EXTENSION, True),
    (_F.DELIVERY_PERIOD_EXTENSION, _C.EXTENSION, Cat.AMENDMENTS, Base.ROLL_EXTENSION, True),
    (_F.PARTIAL_TERMINATION, _C.TERMINATION, Cat.TERMINATION, None, True),
    (_F.FULL_TERMINATION, _C.TERMINATION, Cat.TERMINATION, Base.EARLY_TERMINATION, True),
    (_F.CANCELLATION, _C.TERMINATION, Cat.TERMINATION, Base.CANCELLATION, True),
    (_F.PROVISIONAL_PAYMENT, _C.SETTLEMENT, Cat.PAYMENT, None, True),
    (_F.FINAL_PAYMENT, _C.SETTLEMENT, Cat.SETTLEMENT, Base.FINAL_SETTLEMENT, True),
    (_F.SETTLEMENT_RECONCILIATION, _C.SETTLEMENT, Cat.RECONCILIATION, None, True),
    (_F.MATURITY, _C.MATURITY, Cat.EXPIRY, Base.MATURITY, False),
    (_F.OBLIGATION_FULFILMENT, _C.MATURITY, Cat.COMPLETION, Base.COMPLETION, True),
)

FORWARD_EVENT_DEFINITIONS: Mapping[ForwardEventType, ForwardEventDefinition] = MappingProxyType({
    kind: ForwardEventDefinition(kind, category, lifecycle_category, shared, observed)
    for kind, category, lifecycle_category, shared, observed in _TABLE
})


def forward_event(event_type, *, event_id: str, instrument_id: str, status=LifecycleEventStatus.OCCURRED,
                  payload: Mapping[str, object] | None = None, **timing) -> LifecycleEvent:
    """Build the shared lifecycle event for a forward event.

    ``timing`` takes the shared event's fields (``occurred_at``, ``effective_at``,
    ``recorded_at``, ``scheduled_at``, ``supersedes_event_id``…).
    """
    definition = FORWARD_EVENT_DEFINITIONS[ForwardEventType(event_type)]
    body = {"forward_event": definition.event_type.value, "forward_category": definition.category.value}
    for key, value in (payload or {}).items():
        if key in body:
            raise ForwardValidationError(f"{key} is reserved")
        body[key] = value
    return LifecycleEvent(event_id=event_id, instrument_id=instrument_id, event_type=definition.recorded_type,
                          status=status, payload=body, **timing)


def is_forward_event(event: LifecycleEvent) -> bool:
    return isinstance(event, LifecycleEvent) and "forward_event" in event.payload


def forward_event_type(event: LifecycleEvent) -> ForwardEventType | None:
    """The forward event type, even when the event is recorded under a shared type."""
    return ForwardEventType(event.payload["forward_event"]) if is_forward_event(event) else None
