"""Event links around existing settlement obligations and non-monetary requirements."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ....core.conventions.settlement.final import FinalObligationKind, RequiredObligationSpec
from ....core.conventions.settlement.physical import DocumentaryRequirement, PhysicalDeliveryMechanism
from ....core.conventions.settlement.types import CashObligation, PhysicalObligation, SettlementObligation
from ...specifications.identifiers import InstrumentId, _text
from ..events.base import to_canonical_event
from ..types import LifecycleEvent, TemporalPoint, _temporal_point

Obligation = CashObligation | PhysicalObligation | DocumentaryRequirement | RequiredObligationSpec


class ObligationStatus(StrEnum):
    CONTINGENT = "contingent"
    PENDING = "pending"
    DUE = "due"
    PARTIALLY_DISCHARGED = "partially_discharged"
    DISCHARGED = "discharged"
    OVERDUE = "overdue"
    FAILED = "failed"
    DISPUTED = "disputed"
    WAIVED = "waived"
    CANCELLED = "cancelled"

    @property
    def resolved(self):
        return self in (self.DISCHARGED, self.WAIVED, self.CANCELLED)


@dataclass(frozen=True, slots=True)
class ObligationAction:
    event: LifecycleEvent
    status: ObligationStatus
    value: Decimal | None = None
    rule_reference: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "event", to_canonical_event(self.event))
        object.__setattr__(self, "status", ObligationStatus(self.status))
        if self.rule_reference is not None:
            object.__setattr__(self, "rule_reference", _text(self.rule_reference, "rule_reference"))
        if self.value is not None:
            if isinstance(self.value, bool) or not isinstance(self.value, (Decimal, int)):
                raise TypeError("Expected Decimal or integer discharge")
            value = Decimal(self.value)
            if not value.is_finite() or value <= 0:
                raise ValueError("Discharge must be finite and positive")
            object.__setattr__(self, "value", value)


@dataclass(frozen=True, slots=True, kw_only=True)
class LinkedObligation:
    """A requirement with its originating event and subsequent dated evidence."""

    obligation: Obligation
    origin: LifecycleEvent
    obligation_id: str
    due_date: date
    condition_id: str | None = None
    mechanism: PhysicalDeliveryMechanism | None = None
    actions: tuple[ObligationAction, ...] = ()
    as_of: TemporalPoint | None = None

    def __post_init__(self):
        from .validation import validate_link

        object.__setattr__(self, "origin", to_canonical_event(self.origin))
        object.__setattr__(self, "obligation_id", _text(self.obligation_id, "obligation_id"))
        object.__setattr__(self, "actions", tuple(self.actions))
        object.__setattr__(self, "as_of", _temporal_point(self.as_of, "as_of"))
        if self.condition_id is not None:
            object.__setattr__(self, "condition_id", _text(self.condition_id, "condition_id"))
        if self.mechanism is not None:
            object.__setattr__(self, "mechanism", PhysicalDeliveryMechanism(self.mechanism))
        validate_link(self)

    @property
    def instrument_id(self):
        return self.origin.instrument_id

    @property
    def status(self):
        from .validation import validate_link

        return validate_link(self)[0]

    @property
    def residual(self):
        from .validation import validate_link

        return validate_link(self)[1]

    def at(self, as_of):
        from .base import visible

        cutoff = _temporal_point(as_of, "as_of")
        if cutoff is None:
            return self
        if not visible(self.origin, cutoff):
            return None
        actions = []
        for action in self.actions:
            if not visible(action.event, cutoff):
                break
            actions.append(action)
        return replace(self, actions=tuple(actions), as_of=cutoff)


@dataclass(frozen=True, slots=True)
class ObligationState:
    instrument_id: InstrumentId
    obligations: tuple[LinkedObligation, ...] = ()

    def __post_init__(self):
        from .validation import validate_obligations

        object.__setattr__(self, "instrument_id", InstrumentId(self.instrument_id))
        object.__setattr__(self, "obligations", tuple(self.obligations))
        validate_obligations(self)

    def __iter__(self):
        return iter(self.obligations)

    def get(self, obligation_id: str) -> LinkedObligation:
        for link in self.obligations:
            if link.obligation_id == obligation_id:
                return link
        raise KeyError(f"Unknown obligation {obligation_id!r}")
