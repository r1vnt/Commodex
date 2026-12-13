"""Validate scope and protect historical evidence before creating replacements."""

from collections.abc import Mapping
from decimal import Decimal

from ...specifications.identifiers import _text
from ..enums import LifecycleEventStatus as Status, LifecycleEventType as Event
from ..types import _compare_same_precision, _temporal_point
from .types import Amendment, AmendmentKind as Kind, PhysicalObligation, as_version

_ALLOWED = {
    Kind.EXPIRY_CHANGE: {Event.EXPIRY, "EXP", "OPT_EXP"},
    Kind.DELIVERY_CHANGE: {Event.DELIVERY_START, Event.DELIVERY_END, Event.FIRST_DELIVERY,
                           Event.LAST_DELIVERY, Event.PARTIAL_DELIVERY, "FDD", "LDD", "DEL_START", "DEL_END"},
    Kind.CONTRACT_EXTENSION: {Event.MATURITY, Event.EXPIRY, Event.NATURAL_TERMINATION, "MAT", "EXP"},
    Kind.PAYMENT_EXTENSION: {Event.PAYMENT_DUE, Event.PREMIUM_PAYMENT, "PAY", "FINAL_PAY"},
}

_FIELDS = {
    Kind.NOVATION: ("old_party_id", "new_party_id"),
    Kind.PRODUCT_REPLACEMENT: ("specification_id", "specification_version"),
    Kind.BENCHMARK_CHANGE: ("benchmark_id",),
    Kind.HOLIDAY_AMENDMENT: ("calendar_id", "calendar_version"),
}


def validate_amendment(version, amendment: Amendment) -> None:
    """Check the proposal and its dependency scope without creating replacements."""
    from .impact_analysis import preview_amendment

    preview_amendment(version, amendment)


def _validate_terms(version, amendment: Amendment) -> None:
    version = as_version(version)
    if not isinstance(amendment, Amendment):
        raise TypeError("Expected Amendment")
    if amendment.expected_version is not None and amendment.expected_version != version.version:
        raise ValueError("Stale amendment baseline")
    cursor = version
    while cursor:
        if cursor.version == amendment.amendment_id:
            raise ValueError("Duplicate amendment ID")
        cursor = cursor.previous
    if version.schedule.as_of and amendment.recorded_at and amendment.recorded_at < version.schedule.as_of:
        raise ValueError("Amendment recorded before baseline information cutoff")
    kind, changes = amendment.kind, amendment.changes
    if kind == Kind.DISRUPTION:
        evidence = changes.get("disruption_evidence")
        if not isinstance(evidence, Mapping) or evidence.get("disruption_id") != amendment.amendment_id:
            raise ValueError("Disruption amendment requires matching evidence")
        action = "adjust_calendar" if amendment.new_dates else "defer"
        if evidence.get("action") != action or (
            amendment.new_dates and set(amendment.new_dates) != set(amendment.event_ids)
        ):
            raise ValueError("Disruption amendment does not match the policy response")
    events = {e.event_id: e for e in version.schedule.events}
    for target in amendment.event_ids:
        if target not in events:
            raise KeyError(f"Unknown amendment target {target}")
        event = events[target]
        if event.status == Status.SUPERSEDED:
            raise ValueError("Cannot amend a superseded record")
        if kind != Kind.CORRECTION and (event.occurred_at is not None or event.status in (
            Status.COMPLETED, Status.OCCURRED, Status.CANCELLED, Status.FAILED
        )):
            raise ValueError("Historical events require a correction")
        if kind in _ALLOWED:
            if event.event_type not in _ALLOWED[kind] or target not in amendment.new_dates:
                raise ValueError(f"Invalid target or missing replacement date for {kind.value}")
            if kind in (Kind.PAYMENT_EXTENSION, Kind.CONTRACT_EXTENSION):
                if event.scheduled_at is None or _compare_same_precision(
                    amendment.new_dates[target], event.scheduled_at, label="extension"
                ) <= 0:
                    raise ValueError("Extension must move the scheduled date forward")
    for field in _FIELDS.get(kind, ()):
        _text(changes.get(field), field)
    if kind == Kind.HOLIDAY_AMENDMENT and any(
        events[key].calendar_id != changes["calendar_id"] for key in amendment.event_ids
    ):
        raise ValueError("Holiday amendment targets a different calendar")
    if kind == Kind.NOVATION and changes["old_party_id"] == changes["new_party_id"]:
        raise ValueError("Novation requires a different party")
    if kind == Kind.CORRECTION:
        if not isinstance(changes.get("payload", {}), Mapping):
            raise TypeError("Expected corrected payload mapping")
        if changes.get("occurred_at") is not None:
            corrected = _temporal_point(changes["occurred_at"], "occurred_at")
            for target in amendment.event_ids:
                prior = events[target].occurred_at
                if prior is None:
                    raise ValueError("Correction cannot manufacture a new occurrence")
                _compare_same_precision(prior, corrected, label="historical correction")
        elif not changes.get("payload") and not amendment.new_dates:
            raise ValueError("Empty historical correction")
    if kind in (Kind.QUANTITY_CHANGE, Kind.PARTIAL_TERMINATION):
        key = "quantities" if kind == Kind.QUANTITY_CHANGE else "reductions"
        values = changes.get(key)
        if not isinstance(values, Mapping) or not values:
            raise ValueError("Expected outstanding obligation amounts")
        outstanding = {x.obligation.obligation_id: x.obligation for x in version.obligations}
        for oid, value in values.items():
            if oid not in outstanding:
                raise KeyError(f"Unknown outstanding obligation {oid}")
            if isinstance(value, bool) or not isinstance(value, (Decimal, int)) or not Decimal(value).is_finite() or value <= 0:
                raise ValueError("Expected a positive finite Decimal or integer")
            obligation = outstanding[oid]
            if kind == Kind.QUANTITY_CHANGE and not isinstance(obligation, PhysicalObligation):
                raise ValueError("Quantity changes require physical obligations")
            original = obligation.quantity if isinstance(obligation, PhysicalObligation) else obligation.amount
            if kind == Kind.PARTIAL_TERMINATION and value >= original:
                raise ValueError("Partial termination must leave a positive remainder")
