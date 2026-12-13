"""Structured exception hierarchy for Commodex instrument lifecycles (Section 26.1).

Extends the shared :class:`CommodexError` base from Core Conventions so
downstream pricing, risk, portfolio, and execution layers can distinguish
validation, scheduling, dependency, transition, provider, version, and
serialisation failures programmatically.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ...core.conventions.exceptions import CommodexError

__all__ = (
    "LifecycleError",
    "LifecycleValidationError",
    "LifecycleGenerationError",
    "LifecycleResolutionError",
    "LifecycleEventError",
    "DuplicateLifecycleEventError",
    "InvalidLifecycleEventError",
    "UnknownLifecycleEventError",
    "InvalidEventSequenceError",
    "LifecycleDependencyError",
    "UnsatisfiedEventDependencyError",
    "CircularEventDependencyError",
    "LifecycleTransitionError",
    "InvalidStateTransitionError",
    "TransitionGuardError",
    "LifecycleDeadlineError",
    "LifecycleNoticeError",
    "LifecycleExpiryError",
    "LifecycleExerciseError",
    "LifecycleDeliveryError",
    "LifecycleNominationError",
    "LifecycleFixingError",
    "LifecycleSettlementError",
    "LifecyclePaymentError",
    "LifecycleObligationError",
    "LifecycleAmendmentError",
    "LifecycleTerminationError",
    "LifecycleProviderError",
    "LifecycleProcessingError",
    "LifecycleVersionError",
    "LifecycleSerialisationError",
    "ALL_LIFECYCLE_EXCEPTIONS",
)


class LifecycleError(CommodexError):
    """Base exception for all instrument lifecycle errors."""

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        instrument_id: str | None = None,
        event_id: str | None = None,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        merged_details: dict[str, Any] = dict(details or {})
        if instrument_id is not None:
            merged_details.setdefault("instrument_id", str(instrument_id))
        if event_id is not None:
            merged_details.setdefault("event_id", str(event_id))
        super().__init__(message)
        self.message = message
        self.code = code or self.__class__.__name__
        self.details = merged_details or None
        self.instrument_id = instrument_id
        self.event_id = event_id


class LifecycleValidationError(LifecycleError):
    """Raised when a lifecycle, event, schedule, or state fails validation."""


class LifecycleGenerationError(LifecycleError):
    """Raised when lifecycle schedule generation fails."""


class LifecycleResolutionError(LifecycleError):
    """Raised when lifecycle rules, profiles, or references cannot be resolved."""


class LifecycleEventError(LifecycleError):
    """Base error for individual lifecycle event failures."""


class DuplicateLifecycleEventError(LifecycleEventError):
    """Raised when an event with a duplicate identifier is inserted or conflicts."""


class InvalidLifecycleEventError(LifecycleEventError):
    """Raised when a lifecycle event definition or payload is invalid."""


class UnknownLifecycleEventError(LifecycleEventError):
    """Raised when a referenced lifecycle event identifier cannot be found."""


class InvalidEventSequenceError(LifecycleEventError):
    """Raised when events violate required chronological or causal ordering."""


class LifecycleDependencyError(LifecycleError):
    """Base error for event dependency graph failures."""


class UnsatisfiedEventDependencyError(LifecycleDependencyError):
    """Raised when an event is processed while mandatory prerequisites remain unsatisfied."""


class CircularEventDependencyError(LifecycleDependencyError):
    """Raised when a cycle is detected in a lifecycle dependency graph."""


class LifecycleTransitionError(LifecycleError):
    """Base error for lifecycle state-machine transition failures."""


class InvalidStateTransitionError(LifecycleTransitionError):
    """Raised when a requested transition between lifecycle states is not permitted."""


class TransitionGuardError(LifecycleTransitionError):
    """Raised when a state-transition guard predicate rejects a transition."""


class LifecycleDeadlineError(LifecycleError):
    """Raised when a contractual cutoff or deadline is missed or invalid."""


class LifecycleNoticeError(LifecycleError):
    """Raised for invalid, late, or conflicting contractual notice operations."""


class LifecycleExpiryError(LifecycleError):
    """Raised for invalid expiry, maturity, or prompt-date operations."""


class LifecycleExerciseError(LifecycleError):
    """Raised for invalid option exercise, assignment, or lapse operations."""


class LifecycleDeliveryError(LifecycleError):
    """Raised for physical delivery schedule, quantity, quality, or transfer failures."""


class LifecycleNominationError(LifecycleError):
    """Raised for nomination window, gate closure, renomination, or allocation failures."""


class LifecycleFixingError(LifecycleError):
    """Raised for missing, disrupted, rejected, or invalid fixing determination operations."""


class LifecycleSettlementError(LifecycleError):
    """Raised for settlement election, calculation, reconciliation, or discharge errors."""


class LifecyclePaymentError(LifecycleError):
    """Raised for invoicing, payment due, confirmation, or shortfall errors."""


class LifecycleObligationError(LifecycleError):
    """Raised for invalid obligation state transitions or discharge mismatches."""


class LifecycleAmendmentError(LifecycleError):
    """Raised for invalid contract, schedule, or historical lifecycle amendments."""


class LifecycleTerminationError(LifecycleError):
    """Raised for invalid contract termination, cancellation, or close-out operations."""


class LifecycleProviderError(LifecycleError):
    """Raised when an external lifecycle provider fails or omits required input."""


class LifecycleProcessingError(LifecycleError):
    """Raised when event processing, batch execution, or replay fails."""


class LifecycleVersionError(LifecycleError):
    """Raised for invalid, incompatible, or missing lifecycle versions."""


class LifecycleSerialisationError(LifecycleError):
    """Raised when serialising or deserialising lifecycle payloads fails."""


ALL_LIFECYCLE_EXCEPTIONS: tuple[type[LifecycleError], ...] = (
    LifecycleError,
    LifecycleValidationError,
    LifecycleGenerationError,
    LifecycleResolutionError,
    LifecycleEventError,
    DuplicateLifecycleEventError,
    InvalidLifecycleEventError,
    UnknownLifecycleEventError,
    InvalidEventSequenceError,
    LifecycleDependencyError,
    UnsatisfiedEventDependencyError,
    CircularEventDependencyError,
    LifecycleTransitionError,
    InvalidStateTransitionError,
    TransitionGuardError,
    LifecycleDeadlineError,
    LifecycleNoticeError,
    LifecycleExpiryError,
    LifecycleExerciseError,
    LifecycleDeliveryError,
    LifecycleNominationError,
    LifecycleFixingError,
    LifecycleSettlementError,
    LifecyclePaymentError,
    LifecycleObligationError,
    LifecycleAmendmentError,
    LifecycleTerminationError,
    LifecycleProviderError,
    LifecycleProcessingError,
    LifecycleVersionError,
    LifecycleSerialisationError,
)
