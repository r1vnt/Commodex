"""Validation for non-numerical event observations, threshold/barrier consistency, and confirmations (Section 27)."""

from __future__ import annotations

from dataclasses import dataclass

from .barrier import BarrierEventObservation, _is_barrier_breached
from .delivery_confirmation import DeliveryConfirmationObservation
from .payment_confirmation import PaymentConfirmationObservation
from .threshold import ThresholdObservation, _check_threshold
from .types import BarrierKind, ConfirmationOutcome

__all__ = (
    "EventValidationIssue",
    "EventValidationResult",
    "validate_threshold_observation",
    "validate_barrier_observation",
    "validate_payment_confirmation",
    "validate_delivery_confirmation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EventValidationIssue:
    """Structured diagnostic emitted during event observation validation."""

    code: str
    message: str
    severity: str = "error"
    field_path: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class EventValidationResult:
    """Immutable validation report for event observables."""

    is_valid: bool
    issues: tuple[EventValidationIssue, ...] = ()

    def __bool__(self) -> bool:
        return self.is_valid

    @property
    def error_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "error")

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(i.code for i in self.issues if i.severity == "warning")


def validate_threshold_observation(obs: ThresholdObservation) -> EventValidationResult:
    """Verify ``is_triggered`` agrees with ``observed_value``, ``threshold_level``, and ``direction``."""
    if not isinstance(obs, ThresholdObservation):
        raise TypeError("obs must be a ThresholdObservation")
    issues: list[EventValidationIssue] = []

    expected = _check_threshold(obs.observed_value, obs.threshold_level, obs.direction)
    if obs.is_triggered is not expected:
        issues.append(
            EventValidationIssue(
                code="THRESHOLD_TRIGGER_INCONSISTENT",
                message=(
                    f"is_triggered={obs.is_triggered} contradicts observed_value={obs.observed_value} "
                    f"{obs.direction.value} threshold_level={obs.threshold_level}"
                ),
                field_path="is_triggered",
            )
        )

    return EventValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_barrier_observation(obs: BarrierEventObservation) -> EventValidationResult:
    """Verify directional barrier breach flag agrees with observed level vs barrier level."""
    if not isinstance(obs, BarrierEventObservation):
        raise TypeError("obs must be a BarrierEventObservation")
    issues: list[EventValidationIssue] = []

    if obs.barrier_kind in (
        BarrierKind.UP_AND_IN,
        BarrierKind.UP_AND_OUT,
        BarrierKind.DOWN_AND_IN,
        BarrierKind.DOWN_AND_OUT,
    ):
        expected = _is_barrier_breached(
            obs.observed_level,
            obs.barrier_level,
            obs.barrier_kind,
            inclusive_touch=obs.inclusive_touch,
        )
        if obs.is_breached is not expected:
            issues.append(
                EventValidationIssue(
                    code="BARRIER_BREACH_INCONSISTENT",
                    message=(
                        f"is_breached={obs.is_breached} contradicts observed_level={obs.observed_level} "
                        f"against {obs.barrier_kind.value} barrier={obs.barrier_level}"
                    ),
                    field_path="is_breached",
                )
            )

    return EventValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_payment_confirmation(
    obs: PaymentConfirmationObservation,
    *,
    require_confirmed: bool = True,
) -> EventValidationResult:
    """Validate payment confirmation observation without mutating any lifecycle obligation."""
    if not isinstance(obs, PaymentConfirmationObservation):
        raise TypeError("obs must be a PaymentConfirmationObservation")
    issues: list[EventValidationIssue] = []

    if require_confirmed and obs.outcome is not ConfirmationOutcome.CONFIRMED:
        issues.append(
            EventValidationIssue(
                code="PAYMENT_NOT_CONFIRMED",
                message=f"Payment confirmation {obs.confirmation_id!r} has outcome={obs.outcome.value!r}",
                field_path="outcome",
            )
        )

    return EventValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )


def validate_delivery_confirmation(
    obs: DeliveryConfirmationObservation,
    *,
    require_confirmed: bool = True,
) -> EventValidationResult:
    """Validate physical delivery confirmation observation chronology and outcome."""
    if not isinstance(obs, DeliveryConfirmationObservation):
        raise TypeError("obs must be a DeliveryConfirmationObservation")
    issues: list[EventValidationIssue] = []

    if require_confirmed and obs.outcome is not ConfirmationOutcome.CONFIRMED:
        issues.append(
            EventValidationIssue(
                code="DELIVERY_NOT_CONFIRMED",
                message=f"Delivery confirmation {obs.confirmation_id!r} has outcome={obs.outcome.value!r}",
                field_path="outcome",
            )
        )
    if obs.completed_at is not None and obs.confirmed_at < obs.completed_at:
        issues.append(
            EventValidationIssue(
                code="CONFIRMATION_PRECEDES_COMPLETION",
                message="confirmed_at cannot precede completed_at",
                field_path="confirmed_at",
            )
        )

    return EventValidationResult(
        is_valid=not any(i.severity == "error" for i in issues),
        issues=tuple(issues),
    )
