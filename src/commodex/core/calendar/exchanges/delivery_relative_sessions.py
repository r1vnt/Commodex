"""Contract/event-relative windows using the shared UTC, date and session engines."""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from datetime import date, timedelta

from ..enums import SessionState
from ..exceptions import HistoricalDataUnavailableError, InvalidSessionError
from ..lifecycle.types import instant
from ..timezones import get_timezone
from ..types import LocalTimestamp, SessionInterval, TimeInterval
from .registry import require_reference
from .types import GateClosureRule, ReferenceMetadata


class SessionAnchor:
    DELIVERY_START = "delivery_start"
    DELIVERY_END = "delivery_end"
    EXPIRY = "expiry"
    FIRST_NOTICE = "first_notice"
    LAST_NOTICE = "last_notice"
    NOMINATION_DEADLINE = "nomination_deadline"
    SETTLEMENT = "settlement"


# Precomputed constants avoid rebuilding sets/timedeltas on every rule instantiation.
_ALLOWED_ANCHORS = frozenset(v for k, v in vars(SessionAnchor).items() if k.isupper())
_INTEGER_OFFSET_BASES = frozenset({"calendar_days", "business_days", "delivery_periods"})
_PROJECTED_STATUS_VALUES = frozenset({"projected", "provisional"})
_ZERO_TIMEDELTA = timedelta(0)
_DATE_FROMORDINAL = date.fromordinal

def _period_end(interval: TimeInterval):
    return interval.end

def _session_sort_key(session: DeliveryRelativeSession):
    return (session.interval.start, session.rule_id)

@dataclass(frozen=True, slots=True)
class DeliveryRelativeSessionRule:
    rule_id: str
    open_anchor: str
    close_anchor: str
    metadata: ReferenceMetadata
    timezone: str
    open_offset: object = _ZERO_TIMEDELTA
    close_offset: object = _ZERO_TIMEDELTA
    offset_basis: str = "elapsed"
    calendar_id: str | None = None
    state: str = "trading"

    def __post_init__(self):
        if type(self.rule_id) is not str or not self.rule_id.strip():
            raise ValueError("Relative sessions need a nonempty rule ID.")
        if (self.open_anchor not in _ALLOWED_ANCHORS or self.close_anchor not in _ALLOWED_ANCHORS):
            raise ValueError("Unknown contractual session anchor.")
        if not isinstance(self.metadata, ReferenceMetadata):
            raise TypeError("Relative rules require source/version metadata.")

        basis = self.offset_basis
        if basis == "elapsed":
            if not (isinstance(self.open_offset, timedelta) and isinstance(self.close_offset, timedelta)):
                raise TypeError("Elapsed offsets require timedelta.")
        elif basis in _INTEGER_OFFSET_BASES:
            if not (
                type(self.open_offset) is int
                and abs(self.open_offset) <= 36600
                and type(self.close_offset) is int
                and abs(self.close_offset) <= 36600
            ):
                raise TypeError("Date/period offsets require bounded integers.")
        else:
            raise ValueError("Unknown relative offset basis.")

        if basis == "business_days" and self.calendar_id is None:
            raise ValueError("Business-relative sessions need an explicit calendar ID.")
        if self.calendar_id is not None and (type(self.calendar_id) is not str or not self.calendar_id.strip()):
            raise ValueError("Calendar ID must be nonempty.")

        if type(self.state) is not SessionState:
            object.__setattr__(self, "state", SessionState.from_wire(self.state))
        get_timezone(self.timezone)


@dataclass(frozen=True, slots=True)
class DeliveryRelativeSession:
    rule_id: str
    interval: SessionInterval
    as_of: object
    metadata: ReferenceMetadata
    calendar_versions: tuple = ()
    recorded_as_of: object = None
    calendar_projected: bool = False
    warnings: tuple = ()

    def __post_init__(self):
        if not isinstance(self.interval, SessionInterval):
            raise TypeError("Expected a resolved SessionInterval.")
        if not isinstance(self.metadata, ReferenceMetadata):
            raise TypeError("Relative sessions require reference metadata.")
        object.__setattr__(self, "as_of", instant(self.as_of))
        if self.recorded_as_of is not None:
            object.__setattr__(self, "recorded_as_of", instant(self.recorded_as_of))
        if type(self.calendar_versions) is not tuple:
            object.__setattr__(self, "calendar_versions", tuple(self.calendar_versions))
        if type(self.warnings) is not tuple:
            object.__setattr__(self, "warnings", tuple(self.warnings))
        if type(self.calendar_projected) is not bool:
            raise TypeError("Projection flags must be Boolean.")

    @property
    def is_projected(self):
        return (
            self.calendar_projected
            or self.metadata.projection_status.value in _PROJECTED_STATUS_VALUES
        )


@dataclass(frozen=True, slots=True)
class DeliveryRelativeSessionSchedule:
    sessions: tuple[DeliveryRelativeSession, ...]

    def __post_init__(self):
        sessions = (
            self.sessions if type(self.sessions) is tuple else tuple(self.sessions)
        )
        object.__setattr__(self, "sessions", sessions)
        # Validate types and rule_id uniqueness in a single pass.
        seen_ids: set[str] = set()
        for s in sessions:
            if not isinstance(s, DeliveryRelativeSession):
                raise TypeError("Expected resolved relative sessions.")
            if s.rule_id in seen_ids:
                raise InvalidSessionError("Duplicate relative session identities.")
            seen_ids.add(s.rule_id)


def _validate_delivery_periods(delivery_periods) -> tuple[TimeInterval, ...]:
    """Validate that delivery periods are non-empty, ordered, and disjoint in one pass."""
    periods = (
        delivery_periods
        if type(delivery_periods) is tuple
        else tuple(delivery_periods)
    )
    prev_end = None
    for period in periods:
        if not isinstance(period, TimeInterval) or period.is_empty():
            raise ValueError("Eligible delivery periods must be ordered/disjoint.")
        if prev_end is not None and prev_end > period.start:
            raise ValueError("Eligible delivery periods must be ordered/disjoint.")
        prev_end = period.end
    return periods


def _shift_delivery_period(
    periods: tuple[TimeInterval, ...], value, offset: int, opening: bool
):
    """O(log P) boundary lookup and displacement on validated ordered/disjoint periods."""
    n = len(periods)
    # First period whose end >= value. Because periods are non-empty and disjoint,
    # value can only match periods[idx].end, periods[idx].start, or periods[idx + 1].start.
    idx = bisect_left(periods, value, key=_period_end)
    start_idx = None
    end_idx = None
    if idx < n:
        p = periods[idx]
        if p.end == value:
            end_idx = idx
            if idx + 1 < n and periods[idx + 1].start == value:
                start_idx = idx + 1
        elif p.start == value:
            start_idx = idx

    if start_idx is None and end_idx is None:
        raise HistoricalDataUnavailableError(
            "Delivery-period displacement requires an exact supplied boundary."
        )

    if opening:
        index, is_start = (
            (start_idx, True) if start_idx is not None else (end_idx, False)
        )
    else:
        index, is_start = (
            (end_idx, False) if end_idx is not None else (start_idx, True)
        )

    target = index + offset  # type: ignore[operator]
    if not 0 <= target < n:
        raise HistoricalDataUnavailableError(
            "Delivery-period offset exceeds supplied coverage."
        )
    return periods[target].start if is_start else periods[target].end


def resolve_delivery_relative_session(
    rule,
    anchors,
    *,
    as_of,
    calendars=None,
    delivery_periods=(),
    strict=True,
    recorded_as_of=None,
    unknown_publication="raise",
    allow_projected=False,
):
    """Resolve absolute anchors without conflating public and ingestion cutoffs.

    At a shared delivery boundary opening offsets follow the next period's
    start; closing offsets follow the preceding period's end. Calendar-relative
    offsets preserve the local clock and reject ambiguous/nonexistent clocks.
    """
    if not isinstance(rule, DeliveryRelativeSessionRule):
        raise TypeError("Expected DeliveryRelativeSessionRule.")
    if type(strict) is not bool:
        raise TypeError("Strict policy must be Boolean.")

    cutoff = instant(as_of)
    recorded = None if recorded_as_of is None else instant(recorded_as_of)
    calendars = {} if calendars is None else calendars

    if rule.open_anchor not in anchors:
        raise HistoricalDataUnavailableError(
            "Missing absolute anchor " + rule.open_anchor + " for " + rule.rule_id
        )
    original = instant(anchors[rule.open_anchor])
    # Convert original to local time once and reuse it during the open shift.
    original_local = original.to_local(rule.timezone)
    open_day = original_local.naive.date()

    if (
        not rule.metadata.effective_from <= open_day
        or (rule.metadata.effective_to is not None and open_day >= rule.metadata.effective_to)
    ):
        raise HistoricalDataUnavailableError(
            "Relative session rule is outside its effective dates."
        )
    require_reference(
        rule.metadata,
        open_day,
        cutoff,
        strict,
        knowledge="public",
        recorded_as_of=recorded,
    )

    if rule.close_anchor == rule.open_anchor:
        close_anchor_ts = original
        close_local = original_local
    else:
        if rule.close_anchor not in anchors:
            raise HistoricalDataUnavailableError(
                "Missing absolute anchor " + rule.close_anchor + " for " + rule.rule_id
            )
        close_anchor_ts = instant(anchors[rule.close_anchor])
        close_local = None

    basis = rule.offset_basis
    versions: tuple = ()
    warnings: tuple = ()
    projected = False

    if basis == "elapsed":
        start = original + rule.open_offset
        end = close_anchor_ts + rule.close_offset
    elif basis == "delivery_periods":
        # Validate delivery_periods once for both open and close endpoints.
        periods = _validate_delivery_periods(delivery_periods)
        start = _shift_delivery_period(periods, original, rule.open_offset, True)
        end = _shift_delivery_period(periods, close_anchor_ts, rule.close_offset, False)
    elif basis == "calendar_days":
        if close_local is None:
            close_local = close_anchor_ts.to_local(rule.timezone)
        start_day = _DATE_FROMORDINAL(open_day.toordinal() + rule.open_offset)
        end_day = _DATE_FROMORDINAL(
            close_local.naive.date().toordinal() + rule.close_offset
        )
        start = LocalTimestamp.from_parts(
            start_day, original_local.naive.time(), rule.timezone
        ).to_utc()
        end = LocalTimestamp.from_parts(
            end_day, close_local.naive.time(), rule.timezone
        ).to_utc()
    else:  # basis == "business_days"
        from ..business_days import add_business_days
        from ..historical import bind_calendar

        if rule.calendar_id not in calendars:
            raise HistoricalDataUnavailableError(
                "Missing relative-session calendar " + str(rule.calendar_id)
            )
        if close_local is None:
            close_local = close_anchor_ts.to_local(rule.timezone)

        # Bind the historical calendar once and reuse it for both endpoints.
        context = {
            "as_of": cutoff,
            "unknown_publication": unknown_publication,
            "allow_projected": allow_projected,
        }
        if recorded is not None:
            context["recorded_as_of"] = recorded
        calendar = bind_calendar(calendars[rule.calendar_id], **context)

        res_start = add_business_days(open_day, rule.open_offset, calendar, as_of=cutoff)
        start_day = getattr(res_start, "value", res_start)
        res_end = add_business_days(
            close_local.naive.date(), rule.close_offset, calendar, as_of=cutoff
        )
        end_day = getattr(res_end, "value", res_end)

        report = calendar.report(None)
        versions = tuple(dict.fromkeys(report.calendar_versions))
        warnings = tuple(sorted(set(report.warnings)))
        projected = report.is_projected

        start = LocalTimestamp.from_parts(
            start_day, original_local.naive.time(), rule.timezone
        ).to_utc()
        end = LocalTimestamp.from_parts(
            end_day, close_local.naive.time(), rule.timezone
        ).to_utc()

    return DeliveryRelativeSession(
        rule.rule_id,
        SessionInterval(start, end, state=rule.state),
        cutoff,
        rule.metadata,
        versions,
        recorded,
        projected,
        warnings,
    )


def generate_delivery_relative_sessions(rules, anchors, **context):
    return DeliveryRelativeSessionSchedule(
        tuple(
            sorted(
                (
                    resolve_delivery_relative_session(r, anchors, **context)
                    for r in rules
                ),
                key=_session_sort_key,
            )
        )
    )


__all__ = (
    "DeliveryRelativeSession",
    "DeliveryRelativeSessionRule",
    "DeliveryRelativeSessionSchedule",
    "GateClosureRule",
    "SessionAnchor",
    "generate_delivery_relative_sessions",
    "resolve_delivery_relative_session",
)