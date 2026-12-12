"""Contractual events and externally published broker cutoffs remain distinguishable."""

from dataclasses import dataclass
from datetime import date, timedelta

from ..lifecycle.enums import EventApplicability, InstrumentType
from ..lifecycle.types import ExternalEventRecord, instant
from ..types import UTCTimestamp
from .enums import RollConstraintSeverity
from .exceptions import (
    RollInformationLeakError,
    UnknownRollEligibility,
)
from .types import RollConstraint


@dataclass(frozen=True, slots=True)
class RollDeadline:
    timestamp: UTCTimestamp | None
    constraints: tuple[tuple[str, UTCTimestamp], ...]
    unresolved_constraints: tuple[str, ...]


def _buffer(value, constraint, *, calendars, as_of):
    if constraint.buffer_basis == "elapsed":
        if not isinstance(value, UTCTimestamp):
            raise UnknownRollEligibility(
                "Elapsed buffer requires an exact event timestamp."
            )
        return value - constraint.buffer
    if constraint.buffer == 0:
        return value
    if type(value) is not date:
        raise UnknownRollEligibility(
            "Date-based buffers require a declared event-local date, not a guessed UTC date."
        )
    if constraint.buffer_basis == "calendar_days":
        return value - timedelta(days=constraint.buffer)
    calendar = calendars.get(constraint.calendar_id)
    if calendar is None:
        raise UnknownRollEligibility(
            "Business/trading safety buffer requires its explicit calendar."
        )
    if constraint.buffer_basis == "business_days":
        from ..business_days import add_business_days

        return add_business_days(value, -constraint.buffer, calendar, as_of=as_of)
    from ..trading_days import add_trading_days

    return add_trading_days(value, -constraint.buffer, calendar, as_of=as_of)


def get_roll_deadline(
    contract,
    constraints=(),
    *,
    as_of,
    calendars=None,
    date_cutoff_resolver=None,
    broker_deadlines=None,
    require_resolved=True,
    role="outgoing",
):
    as_of = instant(as_of)
    calendars, broker_deadlines = calendars or {}, broker_deadlines or {}
    constraints = list(constraints)
    if contract.lifecycle.as_of is None or contract.lifecycle.as_of > as_of:
        raise RollInformationLeakError(
            "A point-in-time lifecycle is required for contractual deadlines."
        )
    # Even an otherwise unconstrained strategy must respect exchange trading termination.
    if contract.reference.instrument_type in (
        InstrumentType.FUTURES,
        InstrumentType.OPTIONS,
    ):
        types = {e.event_type.value for e in contract.lifecycle.events}
        kind = next((k for k in ("LTT", "OPT_LTD", "LTD") if k in types), None)
        if kind is None:
            raise UnknownRollEligibility(
                "The contractual trading-termination event is missing."
            )
        if not any(
            c.kind == "event_deadline"
            and c.event_type == kind
            and c.applies_to in ("all", role)
            for c in constraints
        ):
            constraints.append(
                RollConstraint(
                    "mandatory_trading_termination", event_type=kind, applies_to=role
                )
            )
    resolved, unresolved = [], []
    for constraint in constraints:
        if (
            constraint.severity != RollConstraintSeverity.HARD
            or constraint.kind not in ("event_deadline", "broker_deadline")
        ):
            continue
        if constraint.applies_to not in ("all", role):
            continue
        value, event = None, None
        if constraint.kind == "broker_deadline":
            record = broker_deadlines.get(constraint.constraint_id)
            if not isinstance(record, ExternalEventRecord):
                unresolved.append(constraint.constraint_id)
                continue
            if record.published_at > as_of or record.recorded_at > as_of:
                raise RollInformationLeakError(
                    "Broker deadline was unavailable at the decision."
                )
            value = record.value
        else:
            events = [
                e
                for e in contract.lifecycle.events
                if e.event_type.value == constraint.event_type
            ]
            if len(events) != 1:
                unresolved.append(constraint.constraint_id)
                continue
            event = events[0]
            if event.applicability == EventApplicability.NOT_APPLICABLE:
                continue
            value = event.value
        if value is None:
            unresolved.append(constraint.constraint_id)
            continue
        try:
            if (
                isinstance(value, UTCTimestamp)
                and constraint.buffer_basis != "elapsed"
                and constraint.buffer
            ):
                if event is None or event.event_date is None:
                    raise UnknownRollEligibility(
                        "Event-local date is unknown for the requested date buffer."
                    )
                value = event.event_date
            value = _buffer(value, constraint, calendars=calendars, as_of=as_of)
            if type(value) is date:
                if date_cutoff_resolver is None:
                    raise UnknownRollEligibility(
                        "A date-only deadline requires an explicitly supplied operational cutoff resolver."
                    )
                value = date_cutoff_resolver(contract, constraint, value, as_of)
                if not isinstance(value, UTCTimestamp):
                    raise UnknownRollEligibility(
                        "Cutoff resolver must return an exact UTC timestamp."
                    )
            resolved.append((constraint.constraint_id, value))
        except UnknownRollEligibility:
            unresolved.append(constraint.constraint_id)
    if unresolved and require_resolved:
        raise UnknownRollEligibility(
            "Unresolved hard deadlines: " + ", ".join(unresolved)
        )
    return RollDeadline(
        min((value for _, value in resolved), default=None),
        tuple(resolved),
        tuple(unresolved),
    )


def get_roll_constraints(strategy):
    return strategy.constraints
