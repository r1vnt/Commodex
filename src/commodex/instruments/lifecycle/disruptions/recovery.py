"""Record externally confirmed recovery or an authorised contractual decision."""

from datetime import date

from ....core.conventions.settlement.exceptions_policy import DisruptionResponseAction as Action
from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus
from ..trading.resumption import resume_trading
from ..trading.trading_status import TradingLifecycleStatus
from ..types import LifecycleEvent, _compare_same_precision, _temporal_point
from .trading_halt import TradingHalt
from .types import DisruptionCase


def lift_trading_halt(halt: TradingHalt, *, resumed_at, source_id):
    at = _temporal_point(resumed_at, "resumed_at")
    if at is None or _compare_same_precision(
        at, halt.suspension.event.occurred_at, label="trading resumption"
    ) < 0:
        raise ValueError("Resumption cannot precede suspension")
    return resume_trading(
        halt.suspension.record, resumed_at=at, source_id=source_id,
        resume_as_close_only=halt.previous.status == TradingLifecycleStatus.CLOSE_ONLY,
    )


def record_recovery(case: DisruptionCase, *, event_id: str, occurred_on: date,
                    source_id: str, evidence_reference: str,
                    contractual_resolution: str | None = None) -> LifecycleEvent:
    """Close the disruption report only. Performance needs independent evidence."""
    if type(occurred_on) is not date or occurred_on < case.facts.occurred_on:
        raise ValueError("Expected a recovery date on or after the disruption")
    if _text(event_id, "event_id") == case.facts.event_id:
        raise ValueError("Recovery requires a separate event ID")
    manual = case.outcome.action_applied == Action.REQUIRE_CONTRACTUAL_RESOLUTION
    if case.permanent or manual or contractual_resolution is not None:
        if not manual or not case.facts.authorised_by_contract:
            raise ValueError("An authorised contractual resolution is required")
        contractual_resolution = _text(contractual_resolution, "contractual_resolution")
    return LifecycleEvent(
        event_id=event_id, instrument_id=case.instrument_id,
        event_type="contractual_resolution" if manual else "disruption_recovery",
        status=LifecycleEventStatus.OCCURRED, occurred_at=occurred_on,
        payload={"disruption_evidence": case.audit_payload(),
                 "source_id": _text(source_id, "source_id"),
                 "evidence_reference": _text(evidence_reference, "evidence_reference"),
                 "contractual_resolution": contractual_resolution},
    )
