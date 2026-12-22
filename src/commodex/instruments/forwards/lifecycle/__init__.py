"""Forward-specific lifecycle events, built on the instrument-wide lifecycle machinery.

Every forward event is a shared ``LifecycleEvent``: it uses the shared event type where one fits and
keeps its forward name in the payload. Amendments keep every terms version with its effective date
and recording time; assignment and novation record supplied legal outcomes without judging them;
extensions, terminate-and-replace, additional forwards and automatic extensions stay distinct, and a
rolling analytical series is not a contractual event at all.
"""

from __future__ import annotations

from .amendments import (
    ContractTermsRecord,
    ForwardAmendment,
    ForwardAmendmentKind,
    TermsVersion,
)
from .assignment import (
    ConsentRecord,
    CounterpartyTransfer,
    LegalOutcome,
    TransferKind,
    assignment,
    counterparty_on,
)
from .cancellation import (
    CancellationBasis,
    CancellationResult,
    ForwardCancellation,
    cancel_forward,
)
from .confirmation import (
    ConfirmationRecord,
    ConfirmationState,
    ScheduleConfirmation,
    confirmation_state,
    schedule_events,
)
from .definitions import (
    FORWARD_EVENT_DEFINITIONS,
    ForwardEventCategory,
    ForwardEventDefinition,
    ForwardEventType,
    forward_event,
    forward_event_type,
    is_forward_event,
)
from .elections import (
    ELECTION_EVENT_TYPES,
    election_events,
)
from .extension import (
    ExtensionBasis,
    ForwardExtension,
    extend,
)
from .initiation import (
    initiation_events,
    scheduled_events,
)
from .maturity import (
    MaturityState,
    maturity_state,
    settlement_events,
)
from .novation import (
    NovationResult,
    apply_novation,
    novation,
)
from .partial_termination import (
    PartialTermination,
    PartialTerminationResult,
    partially_terminate,
)
from .rollovers import (
    Rollover,
    RolloverKind,
    roll,
)
from .termination import (
    FullTermination,
    TerminationBasis,
    TerminationResult,
    terminate,
)

__all__ = [
    "ELECTION_EVENT_TYPES",
    "FORWARD_EVENT_DEFINITIONS",
    "CancellationBasis",
    "CancellationResult",
    "ConfirmationRecord",
    "ConfirmationState",
    "ConsentRecord",
    "ContractTermsRecord",
    "CounterpartyTransfer",
    "ExtensionBasis",
    "ForwardAmendment",
    "ForwardAmendmentKind",
    "ForwardCancellation",
    "ForwardEventCategory",
    "ForwardEventDefinition",
    "ForwardEventType",
    "ForwardExtension",
    "FullTermination",
    "LegalOutcome",
    "MaturityState",
    "NovationResult",
    "PartialTermination",
    "PartialTerminationResult",
    "Rollover",
    "RolloverKind",
    "ScheduleConfirmation",
    "TerminationBasis",
    "TerminationResult",
    "TermsVersion",
    "TransferKind",
    "apply_novation",
    "assignment",
    "cancel_forward",
    "confirmation_state",
    "counterparty_on",
    "election_events",
    "extend",
    "forward_event",
    "forward_event_type",
    "initiation_events",
    "is_forward_event",
    "maturity_state",
    "novation",
    "partially_terminate",
    "roll",
    "schedule_events",
    "scheduled_events",
    "settlement_events",
    "terminate",
]
