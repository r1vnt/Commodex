"""Non-numerical event observables package (Section 27).

Represents externally supplied occurrences, confirmations, barrier/threshold triggers,
disruptions, operational events, and documentary events strictly as immutable observations
distinct from Lifecycle state transitions.
"""

from __future__ import annotations

from .barrier import BarrierEventObservation, evaluate_barrier_event
from .confirmation import ConfirmationObservation, record_confirmation
from .delivery_confirmation import (
    DeliveryConfirmationObservation,
    record_delivery_confirmation,
)
from .disruption import DisruptionEventObservation, record_disruption_event
from .documentary_event import DocumentaryEventObservation, record_documentary_event
from .exercise_confirmation import (
    ExerciseConfirmationObservation,
    record_exercise_confirmation,
)
from .occurrence import EventOccurrenceObservation, record_event_occurrence
from .operational_event import OperationalEventObservation, record_operational_event
from .payment_confirmation import (
    PaymentConfirmationObservation,
    record_payment_confirmation,
)
from .registry_confirmation import (
    RegistryConfirmationObservation,
    record_registry_confirmation,
)
from .settlement_confirmation import (
    SettlementConfirmationObservation,
    record_settlement_confirmation,
)
from .threshold import ThresholdObservation, evaluate_threshold_event
from .types import (
    BarrierKind,
    BarrierMonitoringBasis,
    ConfirmationOutcome,
    DisruptionCategory,
    DocumentaryEventKind,
    EventObservation,
    EventObservationKind,
    OperationalEventKind,
    ThresholdDirection,
)
from .validation import (
    EventValidationIssue,
    EventValidationResult,
    validate_barrier_observation,
    validate_delivery_confirmation,
    validate_payment_confirmation,
    validate_threshold_observation,
)

__all__ = (
    # types
    "EventObservationKind",
    "ConfirmationOutcome",
    "ThresholdDirection",
    "BarrierKind",
    "BarrierMonitoringBasis",
    "DisruptionCategory",
    "OperationalEventKind",
    "DocumentaryEventKind",
    "EventObservation",
    # occurrence, confirmation, threshold, barrier, disruption
    "EventOccurrenceObservation",
    "record_event_occurrence",
    "ConfirmationObservation",
    "record_confirmation",
    "ThresholdObservation",
    "evaluate_threshold_event",
    "BarrierEventObservation",
    "evaluate_barrier_event",
    "DisruptionEventObservation",
    "record_disruption_event",
    # domain confirmations, operational & documentary events
    "DeliveryConfirmationObservation",
    "record_delivery_confirmation",
    "PaymentConfirmationObservation",
    "record_payment_confirmation",
    "ExerciseConfirmationObservation",
    "record_exercise_confirmation",
    "SettlementConfirmationObservation",
    "record_settlement_confirmation",
    "RegistryConfirmationObservation",
    "record_registry_confirmation",
    "OperationalEventObservation",
    "record_operational_event",
    "DocumentaryEventObservation",
    "record_documentary_event",
    # validation
    "EventValidationIssue",
    "EventValidationResult",
    "validate_threshold_observation",
    "validate_barrier_observation",
    "validate_payment_confirmation",
    "validate_delivery_confirmation",
)
