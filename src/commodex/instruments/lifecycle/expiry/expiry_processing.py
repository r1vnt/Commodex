"""Expiry processing generating observed EXPIRY and derived post-expiry obligation events.

Strictly enforces that ``expired`` does NOT mean ``settled``, ``terminated``, or
``completed`` whenever post-expiry obligations remain outstanding.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import InstrumentId, _text
from ..enums import LifecycleEventStatus, LifecycleEventType
from ..events.factory import create_derived_event, create_observed_event
from ..types import LifecycleEvent, TemporalPoint
from .expiration_outcomes import ExpiryOutcomeResolution, resolve_expiry_outcome
from .types import ExpirationOutcomeType, ExpiryRecord, PostExpiryObligation

__all__ = (
    "ExpiryProcessingResult",
    "process_expiry",
)

_OUTCOME_TO_DERIVED_EVENT: dict[ExpirationOutcomeType, LifecycleEventType] = {
    ExpirationOutcomeType.NO_FURTHER_OBLIGATION: LifecycleEventType.LAPSE,
    ExpirationOutcomeType.CASH_SETTLEMENT: LifecycleEventType.CASH_SETTLEMENT,
    ExpirationOutcomeType.PHYSICAL_DELIVERY: LifecycleEventType.PHYSICAL_SETTLEMENT,
    ExpirationOutcomeType.POSITION_CREATION: LifecycleEventType.POSITION_CREATION,
    ExpirationOutcomeType.SETTLEMENT_ELECTION: LifecycleEventType.FINAL_SETTLEMENT,
    ExpirationOutcomeType.OUTSTANDING_FIXING: LifecycleEventType.FIXING,
    ExpirationOutcomeType.OUTSTANDING_PAYMENT: LifecycleEventType.PAYMENT_DUE,
    ExpirationOutcomeType.PARTIAL_CONTINUATION: LifecycleEventType.AMENDMENT,
}


@dataclass(frozen=True, slots=True)
class ExpiryProcessingResult:
    """Structured result of processing an instrument's expiration."""

    record: ExpiryRecord
    outcome: ExpiryOutcomeResolution
    expiry_event: LifecycleEvent
    derived_events: tuple[LifecycleEvent, ...] = ()
    post_expiry_obligations: tuple[PostExpiryObligation, ...] = ()

    @property
    def is_expired(self) -> bool:
        return self.record.is_expired_confirmed

    @property
    def is_settled(self) -> bool:
        return self.record.is_settled

    @property
    def is_completed(self) -> bool:
        return self.record.is_completed


def process_expiry(
    record: ExpiryRecord,
    *,
    occurred_at: TemporalPoint | datetime,
    source_id: str,
    outcome: ExpiryOutcomeResolution | None = None,
    settlement_method: str | None = None,
    exercised: bool | None = None,
    exercise_creates_position: bool = False,
    fixing_pending: bool = False,
    payment_pending: bool = False,
    elected_method: str | None = None,
    surviving_leg_ids: Iterable[InstrumentId | str] = (),
    obligation_due_at: TemporalPoint | None = None,
    published_at: datetime | UTCTimestamp | None = None,
    recorded_at: datetime | UTCTimestamp | None = None,
    processed_at: datetime | UTCTimestamp | None = None,
) -> ExpiryProcessingResult:
    """Process expiration of ``record``, producing observed EXPIRY and derived post-expiry events.

    Never marks ``is_settled=True`` automatically; marks ``is_completed=True``
    ONLY when ``outcome.clears_all_obligations`` is True (e.g., option lapse).
    """
    if not isinstance(record, ExpiryRecord):
        raise TypeError("record must be an ExpiryRecord")
    src = _text(source_id, "source_id")
    resolved = outcome or resolve_expiry_outcome(
        record,
        settlement_method=settlement_method,
        exercised=exercised,
        exercise_creates_position=exercise_creates_position,
        fixing_pending=fixing_pending,
        payment_pending=payment_pending,
        elected_method=elected_method,
        surviving_leg_ids=surviving_leg_ids,
        obligation_due_at=obligation_due_at,
    )

    exp_event = create_observed_event(
        instrument_id=record.instrument_id,
        event_type=LifecycleEventType.EXPIRY,
        occurred_at=occurred_at,
        source_id=src,
        status=LifecycleEventStatus.COMPLETED,
        published_at=published_at,
        recorded_at=recorded_at,
        processed_at=processed_at,
        specification_version=record.specification_version,
        metadata=record.metadata,
        payload={
            "expiration_type": record.expiration_type.value,
            "outcome_type": resolved.outcome_type.value,
            "clears_all_obligations": resolved.clears_all_obligations,
        },
    ).to_lifecycle_event()

    derived_type = _OUTCOME_TO_DERIVED_EVENT[resolved.outcome_type]
    derived_status = (
        LifecycleEventStatus.COMPLETED
        if resolved.clears_all_obligations
        else LifecycleEventStatus.PENDING
    )
    derived_ev = create_derived_event(
        instrument_id=record.instrument_id,
        event_type=derived_type,
        source_event_ids=(exp_event.event_id,),
        derivation_rule_id=f"EXPIRY_OUTCOME:{resolved.outcome_type.value}",
        status=derived_status,
        scheduled_at=obligation_due_at,
        effective_at=occurred_at if resolved.clears_all_obligations else obligation_due_at,
        processed_at=processed_at,
        specification_version=record.specification_version,
        metadata=record.metadata,
        payload={
            "outcome_type": resolved.outcome_type.value,
            "obligation_ids": tuple(o.obligation_id for o in resolved.obligations),
        },
    ).to_lifecycle_event()

    all_obs = (*record.post_expiry_obligations, *resolved.obligations)
    updated = replace(
        record,
        expiry_at=record.expiry_at if record.expiry_at is not None else occurred_at,  # type: ignore[arg-type]
        outcome_type=resolved.outcome_type,
        is_expired_confirmed=True,
        is_settled=False,  # Expiry itself NEVER settles an instrument
        is_completed=resolved.clears_all_obligations and not any(not o.is_discharged for o in all_obs),
        post_expiry_obligations=all_obs,
        surviving_leg_ids=resolved.surviving_leg_ids or record.surviving_leg_ids,
    )
    return ExpiryProcessingResult(
        record=updated,
        outcome=resolved,
        expiry_event=exp_event,
        derived_events=(derived_ev,),
        post_expiry_obligations=resolved.obligations,
    )
