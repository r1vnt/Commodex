"""Explicit timestamp resolution, without implicit session-close or midnight rules."""

from datetime import UTC, date, datetime, timezone

from ..expiry.rule_registry import visible
from ..types import LocalTimestamp, UTCTimestamp
from .enums import CutoffType, EventResolutionStatus
from .types import LifecycleError, MissingLifecycleInput


def resolve_cutoff(
    rule, value, *, resolve_event, context, as_of, recorded_as_of, strict=True
):
    kind = rule.cutoff_type
    if kind == CutoffType.DATE_ONLY:
        if type(value) is not date:
            raise LifecycleError("DATE_ONLY requires a date-valued calculation.")
        return value
    if kind == CutoffType.EXPLICIT_TIMESTAMP:
        return rule.timestamp
    if kind in (CutoffType.RELATIVE_TIMESTAMP, CutoffType.UNDERLYING_EVENT):
        result = resolve_event(rule.reference).value
        if not isinstance(result, UTCTimestamp):
            raise MissingLifecycleInput("Relative cutoff requires an exact timestamp.")
        return result + rule.delta
    if kind in (
        CutoffType.FIXED_LOCAL_TIME,
        CutoffType.FIXED_UTC_TIME,
        CutoffType.FIXED_OFFSET_TIME,
    ):
        if type(value) is not date:
            raise LifecycleError("A fixed clock cutoff requires a date anchor.")
        local = datetime.combine(value, rule.local_time)
        if kind == CutoffType.FIXED_LOCAL_TIME:
            return LocalTimestamp(local, rule.timezone).to_utc(
                ambiguous=rule.ambiguous, nonexistent=rule.nonexistent
            )
        zone = UTC if kind == CutoffType.FIXED_UTC_TIME else timezone(rule.offset)
        return UTCTimestamp(local.replace(tzinfo=zone))
    # Session/auction/clearing values are supplied by an adapter as timestamped,
    # auditable records. A generic close can never substitute for a settlement cutoff.
    key = rule.source_key
    record = context.cutoff_values.get(key)
    if record is None or not visible(record, as_of, recorded_as_of):
        raise MissingLifecycleInput(f"Missing visible {kind.value} cutoff {key!r}.")
    if record.status in (
        EventResolutionStatus.CANCELLED,
        EventResolutionStatus.WITHDRAWN,
        EventResolutionStatus.UNAVAILABLE,
        EventResolutionStatus.UNRESOLVED,
    ):
        raise MissingLifecycleInput("The supplied cutoff is unavailable or withdrawn.")
    if strict and (
        not record.provenance
        or record.status
        in (EventResolutionStatus.PROJECTED, EventResolutionStatus.PROVISIONAL)
    ):
        raise MissingLifecycleInput(
            "Strict cutoff resolution requires confirmed source provenance."
        )
    if not isinstance(record.value, UTCTimestamp):
        raise LifecycleError("Session/auction cutoff must be an exact timestamp.")
    if type(value) is date:
        if rule.timezone is None:
            raise LifecycleError("Session cutoffs require an explicit date timezone.")
        if record.value.to_local(rule.timezone).naive.date() != value:
            raise LifecycleError(
                "Supplied cutoff does not belong to the calculated event date."
            )
    return record.value + rule.delta
