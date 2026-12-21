"""Join lifecycle evidence and cashflow reconciliation at an explicit cutoff."""

from datetime import date

from ..exceptions import MissingSpotInputError, SpotValidationError
from ..settlement import link_registry_settlement, reconcile_spot_settlement


def validate_snapshot(plan, cutoff):
    """Check evidence before using it to unlock pricing or any other stage."""
    if cutoff is None:
        raise MissingSpotInputError("knowledge_time")
    for event in plan.events:
        for point in (event.occurred_at, event.published_at, event.recorded_at):
            if point is None:
                continue
            if (point > cutoff.date() if type(point) is date else point.value > cutoff):
                raise SpotValidationError("Settlement snapshot exceeds knowledge time")


def reconcile_evidence(plan, context, *, registry_settlement, payment_events, documents, dvp_reference):
    cutoff = context.as_of.value
    if registry_settlement is not None:
        plan = link_registry_settlement(plan, registry_settlement)
    visible = tuple(event for event in payment_events if event.event_timestamp <= cutoff)
    return reconcile_spot_settlement(plan, visible, as_of_date=cutoff.date(),
                                     documents=documents, dvp_reference=dvp_reference)
