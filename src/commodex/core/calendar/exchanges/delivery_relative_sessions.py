"""Contract/event-relative windows using the shared UTC, date and session engines."""

import itertools
from dataclasses import dataclass
from datetime import timedelta

from ..enums import SessionState
from ..exceptions import HistoricalDataUnavailableError, InvalidSessionError
from ..lifecycle.types import instant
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


@dataclass(frozen=True, slots=True)
class DeliveryRelativeSessionRule:
    rule_id: str
    open_anchor: str
    close_anchor: str
    metadata: ReferenceMetadata
    timezone: str
    open_offset: object = timedelta()
    close_offset: object = timedelta()
    offset_basis: str = "elapsed"
    calendar_id: str | None = None
    state: str = "trading"

    def __post_init__(self):
        if type(self.rule_id) is not str or not self.rule_id.strip():
            raise ValueError("Relative sessions need a nonempty rule ID.")
        allowed = {v for k, v in vars(SessionAnchor).items() if k.isupper()}
        if self.open_anchor not in allowed or self.close_anchor not in allowed:
            raise ValueError("Unknown contractual session anchor.")
        if not isinstance(self.metadata, ReferenceMetadata):
            raise TypeError("Relative rules require source/version metadata.")
        if self.offset_basis == "elapsed":
            if not all(
                isinstance(v, timedelta) for v in (self.open_offset, self.close_offset)
            ):
                raise TypeError("Elapsed offsets require timedelta.")
        elif self.offset_basis in (
            "calendar_days",
            "business_days",
            "delivery_periods",
        ):
            if not all(
                type(v) is int and abs(v) <= 36600
                for v in (self.open_offset, self.close_offset)
            ):
                raise TypeError("Date/period offsets require bounded integers.")
        else:
            raise ValueError("Unknown relative offset basis.")
        if self.offset_basis == "business_days" and self.calendar_id is None:
            raise ValueError("Business-relative sessions need an explicit calendar ID.")
        if self.calendar_id is not None and (
            type(self.calendar_id) is not str or not self.calendar_id.strip()
        ):
            raise ValueError("Calendar ID must be nonempty.")
        object.__setattr__(self, "state", SessionState.from_wire(self.state))
        from ..timezones import get_timezone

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
        object.__setattr__(self, "calendar_versions", tuple(self.calendar_versions))
        object.__setattr__(self, "warnings", tuple(self.warnings))
        if type(self.calendar_projected) is not bool:
            raise TypeError("Projection flags must be Boolean.")

    @property
    def is_projected(self):
        return self.calendar_projected or self.metadata.projection_status.value in (
            "projected",
            "provisional",
        )


@dataclass(frozen=True, slots=True)
class DeliveryRelativeSessionSchedule:
    sessions: tuple[DeliveryRelativeSession, ...]

    def __post_init__(self):
        object.__setattr__(self, "sessions", tuple(self.sessions))
        if any(not isinstance(s, DeliveryRelativeSession) for s in self.sessions):
            raise TypeError("Expected resolved relative sessions.")
        if len({s.rule_id for s in self.sessions}) != len(self.sessions):
            raise InvalidSessionError("Duplicate relative session identities.")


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
    versions = []
    warnings = []
    projected = False

    def point(name):
        if name not in anchors:
            raise HistoricalDataUnavailableError(
                "Missing absolute anchor " + name + " for " + rule.rule_id
            )
        return instant(anchors[name])

    original = point(rule.open_anchor)
    day = original.to_local(rule.timezone).naive.date()
    if (
        not rule.metadata.effective_from <= day
        or rule.metadata.effective_to is not None
        and day >= rule.metadata.effective_to
    ):
        raise HistoricalDataUnavailableError(
            "Relative session rule is outside its effective dates."
        )
    require_reference(
        rule.metadata, day, cutoff, strict, knowledge="public", recorded_as_of=recorded
    )

    def shift(value, offset, opening):
        nonlocal projected
        if rule.offset_basis == "elapsed":
            return value + offset
        if rule.offset_basis == "delivery_periods":
            periods = tuple(delivery_periods)
            if any(
                not isinstance(v, TimeInterval) or v.is_empty() for v in periods
            ) or any(a.end > b.start for a, b in itertools.pairwise(periods)):
                raise ValueError("Eligible delivery periods must be ordered/disjoint.")
            edges = [
                (i, "start") for i, v in enumerate(periods) if v.start == value
            ] + [(i, "end") for i, v in enumerate(periods) if v.end == value]
            if not edges:
                raise HistoricalDataUnavailableError(
                    "Delivery-period displacement requires an exact supplied boundary."
                )
            preferred = "start" if opening else "end"
            index, edge = next((e for e in edges if e[1] == preferred), edges[0])
            target = index + offset
            if not 0 <= target < len(periods):
                raise HistoricalDataUnavailableError(
                    "Delivery-period offset exceeds supplied coverage."
                )
            return getattr(periods[target], edge)
        local = value.to_local(rule.timezone)
        day = local.naive.date()
        if rule.offset_basis == "calendar_days":
            day += timedelta(days=offset)
        else:
            from ..business_days import add_business_days
            from ..historical import bind_calendar

            if rule.calendar_id not in calendars:
                raise HistoricalDataUnavailableError(
                    "Missing relative-session calendar " + str(rule.calendar_id)
                )
            context = {
                "as_of": cutoff,
                "unknown_publication": unknown_publication,
                "allow_projected": allow_projected,
            }
            if recorded is not None:
                context["recorded_as_of"] = recorded
            calendar = bind_calendar(calendars[rule.calendar_id], **context)
            result = add_business_days(day, offset, calendar, as_of=cutoff)
            day = result.value if hasattr(result, "value") else result
            report = calendar.report(None)
            versions.extend(report.calendar_versions)
            warnings.extend(report.warnings)
            projected |= report.is_projected
        return LocalTimestamp.from_parts(
            day, local.naive.time(), rule.timezone
        ).to_utc()

    start = shift(original, rule.open_offset, True)
    end = shift(point(rule.close_anchor), rule.close_offset, False)
    return DeliveryRelativeSession(
        rule.rule_id,
        SessionInterval(start, end, state=rule.state),
        cutoff,
        rule.metadata,
        tuple(dict.fromkeys(versions)),
        recorded,
        projected,
        tuple(sorted(set(warnings))),
    )


def generate_delivery_relative_sessions(rules, anchors, **context):
    return DeliveryRelativeSessionSchedule(
        tuple(
            sorted(
                (
                    resolve_delivery_relative_session(r, anchors, **context)
                    for r in rules
                ),
                key=lambda s: (s.interval.start, s.rule_id),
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
