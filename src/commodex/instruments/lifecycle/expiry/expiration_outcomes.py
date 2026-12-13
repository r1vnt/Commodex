"""Expiration outcome resolution and post-expiry obligation queries (Section 9.3)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ...specifications.identifiers import InstrumentId
from ..types import TemporalPoint
from .types import ExpirationOutcomeType, ExpiryRecord, PostExpiryObligation

__all__ = (
    "ExpiryOutcomeResolution",
    "resolve_expiry_outcome",
    "get_post_expiry_obligations",
)


@dataclass(frozen=True, slots=True)
class ExpiryOutcomeResolution:
    """Resolved contractual consequence of instrument expiration."""

    outcome_type: ExpirationOutcomeType
    obligations: tuple[PostExpiryObligation, ...] = ()
    surviving_leg_ids: tuple[InstrumentId, ...] = ()
    clears_all_obligations: bool = False
    reason: str = ""


def resolve_expiry_outcome(
    record: ExpiryRecord,
    *,
    settlement_method: str | None = None,
    exercised: bool | None = None,
    exercise_creates_position: bool = False,
    fixing_pending: bool = False,
    payment_pending: bool = False,
    elected_method: str | None = None,
    surviving_leg_ids: Iterable[InstrumentId | str] = (),
    obligation_due_at: TemporalPoint | None = None,
) -> ExpiryOutcomeResolution:
    """Resolve the post-expiry outcome across all 8 Section 9.3 contractual cases."""
    if not isinstance(record, ExpiryRecord):
        raise TypeError("record must be an ExpiryRecord")

    inst = record.instrument_id
    legs = tuple(InstrumentId(x) for x in surviving_leg_ids) or record.surviving_leg_ids
    method = (elected_method or record.elected_settlement_method or settlement_method or "").strip().lower()

    # 1. Option lapses -> No further obligation
    if exercised is False:
        return ExpiryOutcomeResolution(
            outcome_type=ExpirationOutcomeType.NO_FURTHER_OBLIGATION,
            obligations=(),
            clears_all_obligations=True,
            reason="Option lapsed unexercised; no post-expiry obligations remain",
        )

    # 2. Multi-leg partial continuation
    if legs:
        ob = PostExpiryObligation(
            obligation_id=f"OB:{inst}:CONTINUATION",
            instrument_id=inst,
            obligation_kind=ExpirationOutcomeType.PARTIAL_CONTINUATION,
            due_at=obligation_due_at,
            description=f"Surviving legs remain active: {', '.join(str(x) for x in legs)}",
        )
        return ExpiryOutcomeResolution(
            outcome_type=ExpirationOutcomeType.PARTIAL_CONTINUATION,
            obligations=(ob,),
            surviving_leg_ids=legs,
            clears_all_obligations=False,
            reason="Leg expired while surviving multi-leg components remain active",
        )

    # 3. Option exercised into futures/underlying position
    if exercised is True and exercise_creates_position:
        ob = PostExpiryObligation(
            obligation_id=f"OB:{inst}:POS_CREATE",
            instrument_id=inst,
            obligation_kind=ExpirationOutcomeType.POSITION_CREATION,
            due_at=obligation_due_at,
            description="Exercised option creates underlying futures position",
        )
        return ExpiryOutcomeResolution(
            outcome_type=ExpirationOutcomeType.POSITION_CREATION,
            obligations=(ob,),
            clears_all_obligations=False,
            reason="Option exercise creates underlying position",
        )

    # 4. Pending fixing reference price
    if fixing_pending:
        ob = PostExpiryObligation(
            obligation_id=f"OB:{inst}:FIXING",
            instrument_id=inst,
            obligation_kind=ExpirationOutcomeType.OUTSTANDING_FIXING,
            due_at=obligation_due_at,
            description="Final settlement reference fixing still pending",
        )
        return ExpiryOutcomeResolution(
            outcome_type=ExpirationOutcomeType.OUTSTANDING_FIXING,
            obligations=(ob,),
            clears_all_obligations=False,
            reason="Instrument expired with benchmark fixing still pending",
        )

    # 5. Alternative settlement election
    if elected_method or record.elected_settlement_method:
        ob = PostExpiryObligation(
            obligation_id=f"OB:{inst}:ELECTION",
            instrument_id=inst,
            obligation_kind=ExpirationOutcomeType.SETTLEMENT_ELECTION,
            due_at=obligation_due_at,
            description=f"Contractual settlement election active ({method})",
        )
        return ExpiryOutcomeResolution(
            outcome_type=ExpirationOutcomeType.SETTLEMENT_ELECTION,
            obligations=(ob,),
            clears_all_obligations=False,
            reason=f"Alternative settlement election ({method}) pending discharge",
        )

    # 6. Outstanding payment due later
    if payment_pending:
        ob = PostExpiryObligation(
            obligation_id=f"OB:{inst}:PAYMENT",
            instrument_id=inst,
            obligation_kind=ExpirationOutcomeType.OUTSTANDING_PAYMENT,
            due_at=obligation_due_at,
            description="Cash payment obligation due after expiry",
        )
        return ExpiryOutcomeResolution(
            outcome_type=ExpirationOutcomeType.OUTSTANDING_PAYMENT,
            obligations=(ob,),
            clears_all_obligations=False,
            reason="Cash payment remains due after expiry",
        )

    # 7. Physical delivery
    if method == "physical":
        ob = PostExpiryObligation(
            obligation_id=f"OB:{inst}:PHYSICAL",
            instrument_id=inst,
            obligation_kind=ExpirationOutcomeType.PHYSICAL_DELIVERY,
            due_at=obligation_due_at,
            description="Physical commodity delivery and invoice obligations remain outstanding",
        )
        return ExpiryOutcomeResolution(
            outcome_type=ExpirationOutcomeType.PHYSICAL_DELIVERY,
            obligations=(ob,),
            clears_all_obligations=False,
            reason="Deliverable contract expired into physical delivery obligations",
        )

    # 8. Cash settlement
    if method == "cash":
        ob = PostExpiryObligation(
            obligation_id=f"OB:{inst}:CASH",
            instrument_id=inst,
            obligation_kind=ExpirationOutcomeType.CASH_SETTLEMENT,
            due_at=obligation_due_at,
            description="Cash settlement obligation due following expiry",
        )
        return ExpiryOutcomeResolution(
            outcome_type=ExpirationOutcomeType.CASH_SETTLEMENT,
            obligations=(ob,),
            clears_all_obligations=False,
            reason="Cash-settled contract expired into final monetary obligation",
        )

    # Default when explicit outcome already set on record
    if record.outcome_type is not None:
        return ExpiryOutcomeResolution(
            outcome_type=record.outcome_type,
            obligations=record.post_expiry_obligations,
            surviving_leg_ids=legs,
            clears_all_obligations=(record.outcome_type is ExpirationOutcomeType.NO_FURTHER_OBLIGATION),
        )

    raise ValueError(
        "Unable to resolve expiry outcome: supply settlement_method, exercised, fixing_pending, "
        "payment_pending, elected_method, or surviving_leg_ids."
    )


def get_post_expiry_obligations(
    record: ExpiryRecord,
    *,
    include_discharged: bool = False,
) -> tuple[PostExpiryObligation, ...]:
    """Return post-expiry contractual obligations recorded on ``record``."""
    if not isinstance(record, ExpiryRecord):
        raise TypeError("record must be an ExpiryRecord")
    if include_discharged:
        return record.post_expiry_obligations
    return tuple(ob for ob in record.post_expiry_obligations if not ob.is_discharged)
