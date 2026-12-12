"""Operator-scoped nomination, renomination and gate-closure deadlines."""

from dataclasses import dataclass
from datetime import date, time, timedelta

from ..lifecycle.types import instant
from ..periods.exceptions import (
    HistoricalPeriodCoverageError,
    IncompatiblePeriodError,
    MissingPeriodContextError,
)
from ..periods.registry import visible
from ..periods.types import record_metadata, text
from ..types import LocalTimestamp, UTCTimestamp
from .common import DeliveryConvention, DeliveryInterval


@dataclass(frozen=True, slots=True)
class NominationRule:
    rule_id: str
    system_id: str
    kind: str
    anchor: str = "start"
    offset: timedelta = timedelta()
    local_clock: time | None = None
    timezone: str | None = None
    calendar_day_offset: int = 0
    business_day_offset: int = 0
    calendar_id: str | None = None
    ambiguous_time: str = "raise"
    nonexistent_time: str = "raise"
    version: str = "1"
    effective_from: date = date.min
    effective_to: date | None = None
    published_at: UTCTimestamp | None = None
    recorded_at: UTCTimestamp | None = None
    is_projected: bool = False
    provenance: tuple = ()

    def __post_init__(self):
        text(self.rule_id)
        text(self.system_id)
        record_metadata(self)
        if self.kind not in (
            "nomination",
            "renomination",
            "gate_closure",
            "surrender",
            "terminal_deadline",
        ):
            raise ValueError("Unknown physical deadline kind.")
        if self.anchor not in ("start", "end", "delivery_date"):
            raise ValueError("Unknown deadline anchor.")
        if not isinstance(self.offset, timedelta):
            raise TypeError("Deadline offset must be timedelta.")
        if any(
            type(v) is not int
            for v in (self.calendar_day_offset, self.business_day_offset)
        ):
            raise TypeError("Deadline day offsets must be integers.")
        if self.anchor == "delivery_date" and self.local_clock is None:
            raise MissingPeriodContextError(
                "Delivery-date deadlines require a local clock."
            )
        if self.local_clock is not None and (
            type(self.local_clock) is not time or self.local_clock.tzinfo is not None
        ):
            raise TypeError("Deadline clock must be a naive local time.")
        if self.anchor != "delivery_date" and (
            self.local_clock is not None
            or self.calendar_day_offset
            or self.business_day_offset
        ):
            raise ValueError(
                "Elapsed start/end offsets and local-date offsets are separate rules."
            )
        if self.business_day_offset and self.calendar_id is None:
            raise MissingPeriodContextError(
                "Business-day deadlines require a named historical calendar."
            )
        if type(self.is_projected) is not bool:
            raise TypeError("Projection status must be bool.")


@dataclass(frozen=True, slots=True)
class NominationDeadline:
    rule_id: str
    rule_version: str
    system_id: str
    kind: str
    delivery_date: date
    deadline: UTCTimestamp
    as_of: UTCTimestamp
    is_projected: bool
    provenance: tuple
    calendar_versions: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "deadline", instant(self.deadline))
        object.__setattr__(self, "as_of", instant(self.as_of))
        object.__setattr__(self, "provenance", tuple(self.provenance))
        object.__setattr__(self, "calendar_versions", tuple(self.calendar_versions))


def resolve_nomination_deadline(
    delivery, rule, convention, *, context, delivery_date=None
):
    if (
        not isinstance(convention, DeliveryConvention)
        or rule.system_id != convention.system_id
    ):
        raise IncompatiblePeriodError(
            "Deadline operator/system does not match the delivery convention."
        )
    if isinstance(delivery, DeliveryInterval) and (
        delivery.convention_id != convention.convention_id
        or delivery.convention_version != convention.version
    ):
        raise IncompatiblePeriodError(
            "Delivery interval uses another convention version."
        )
    if hasattr(delivery, "as_of") and delivery.as_of != context.as_of:
        raise HistoricalPeriodCoverageError(
            "Deadline and delivery must use the same information cutoff."
        )
    if not visible(rule, context.as_of):
        raise HistoricalPeriodCoverageError(
            "Deadline amendment was unavailable at the information cutoff."
        )
    if rule.is_projected and not context.allow_projected:
        raise HistoricalPeriodCoverageError("Projected deadlines require permission.")
    from ..periods.profiles import operational_day, require_profile

    require_profile(convention.profile, context)
    label = (
        delivery.delivery_date
        if isinstance(delivery, DeliveryInterval)
        else delivery_date or operational_day(delivery.start, convention.profile)
    )
    if (
        not rule.effective_from <= label
        or rule.effective_to is not None
        and label >= rule.effective_to
    ):
        raise HistoricalPeriodCoverageError(
            "Deadline rule is outside its effective date range."
        )
    if context.strict:
        from ..lifecycle.event_graphs import _verified_sources

        if not _verified_sources(rule.provenance, context.as_of):
            raise HistoricalPeriodCoverageError(
                "Strict deadlines require verified operator-rule provenance."
            )
    versions = list(context.calendar_versions)
    calendar_projected = False
    if rule.anchor == "delivery_date":
        day = label + timedelta(days=rule.calendar_day_offset)
        if rule.business_day_offset:
            from ..business_days import add_business_days
            from ..historical import bind_calendar
            from ..registry import CalendarRegistry

            calendar = context.calendars.get(rule.calendar_id)
            if calendar is None:
                raise MissingPeriodContextError(
                    "Deadline business calendar was not supplied."
                )
            options = {
                "as_of": context.as_of,
                "allow_projected": context.allow_projected,
                "unknown_publication": context.unknown_publication,
            }
            if isinstance(calendar, CalendarRegistry):
                versions.append(
                    f"{rule.calendar_id}:registry:{calendar.registry_hash()}"
                )
                calendar = bind_calendar(
                    registry=calendar, calendar_id=rule.calendar_id, **options
                )
            else:
                calendar = bind_calendar(calendar, **options)
            day = add_business_days(
                day, rule.business_day_offset, calendar, as_of=context.as_of
            )
            report = calendar.report(None)
            calendar_projected = report.is_projected
            versions.extend(
                f"{key}:{version}"
                for key, version in report.calendar_versions
                if key is not None and version is not None
            )
        clock_zone = rule.timezone or convention.profile.timezone
        if (
            convention.profile.fixed_offset is not None
            and clock_zone == convention.profile.timezone
        ):
            from ..periods.profiles import local_boundary

            deadline = (
                local_boundary(day, rule.local_clock, convention.profile) + rule.offset
            )
        else:
            deadline = (
                LocalTimestamp.from_parts(day, rule.local_clock, clock_zone).to_utc(
                    ambiguous=rule.ambiguous_time, nonexistent=rule.nonexistent_time
                )
                + rule.offset
            )
    else:
        deadline = (
            delivery.start if rule.anchor == "start" else delivery.end
        ) + rule.offset
    return NominationDeadline(
        rule.rule_id,
        rule.version,
        rule.system_id,
        rule.kind,
        label,
        deadline,
        context.as_of,
        rule.is_projected
        or convention.profile.is_projected
        or calendar_projected
        or getattr(delivery, "is_projected", False),
        rule.provenance + convention.profile.provenance,
        tuple(sorted(set(versions))),
    )


def nomination_schedule(schedule, rules, *, context, max_deadlines=100000):
    """One dated operator cycle per labelled delivery day; not one per half hour."""
    from ..periods.profiles import operational_boundary
    from ..types import TimeInterval

    rules = tuple(rules)
    if schedule.period.as_of != context.as_of:
        raise HistoricalPeriodCoverageError(
            "Schedule and deadlines need the same information cutoff."
        )
    if type(max_deadlines) is not int or not 1 <= max_deadlines <= 1000000:
        raise ValueError("Invalid deadline count bound.")
    labels = sorted({i.delivery_date for i in schedule.intervals})
    result = []
    if len(labels) * len(rules) > max_deadlines:
        raise ValueError("Deadline schedule exceeds its materialisation bound.")
    for label in labels:
        interval = TimeInterval(
            operational_boundary(label, schedule.convention.profile),
            operational_boundary(
                label + timedelta(days=1), schedule.convention.profile
            ),
        )
        for rule in rules:
            result.append(
                resolve_nomination_deadline(
                    interval,
                    rule,
                    schedule.convention,
                    context=context,
                    delivery_date=label,
                )
            )
    return tuple(sorted(result, key=lambda d: (d.deadline, d.rule_id)))


def renomination_deadlines(
    delivery, rule, convention, *, context, every, stop, max_deadlines=10000
):
    """Repeat an explicitly supplied elapsed operator cycle; no universal NA/EU cycles."""
    if rule.kind != "renomination":
        raise IncompatiblePeriodError("Choose a renomination rule.")
    if not isinstance(every, timedelta) or every <= timedelta():
        raise ValueError("Cycle spacing must be positive.")
    if type(max_deadlines) is not int or not 1 <= max_deadlines <= 1000000:
        raise ValueError("Invalid deadline count bound.")
    from dataclasses import replace

    first = resolve_nomination_deadline(delivery, rule, convention, context=context)
    stop = instant(stop)
    result = []
    current = first.deadline
    while current < stop:
        if len(result) >= max_deadlines:
            raise ValueError("Renomination cycle exceeds its count bound.")
        result.append(replace(first, deadline=current))
        current += every
    return tuple(result)
