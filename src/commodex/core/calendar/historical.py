"""Per-calculation historical resolution shared by calendar arithmetic engines.

Registry and version-history instances are explicit and snapshotted once. Every
candidate date gets its own effective version at the same public information
cutoff. Ingestion time is filtered only by an explicit recorded_as_of cutoff.
Unknown publication times require either rejection (default) or explicit
include_unpublished policy; known future publications are always excluded. No
current-calendar fallback or process-global registry/cache is used.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from functools import wraps
from inspect import signature
from threading import RLock

from .constants import UTC_TZ
from .exceptions import (
    HistoricalDataUnavailableError,
    UnconfirmedCalendarError,
    UnsupportedSerialisationError,
)
from .types import CalendarDefinition, CalendarSnapshot, UTCTimestamp


def _instant(value):
    return (
        None
        if value is None
        else value
        if isinstance(value, UTCTimestamp)
        else UTCTimestamp(value)
    )


@dataclass(frozen=True, slots=True)
class HistoricalArithmeticResult:
    value: object
    as_of: UTCTimestamp | None
    calendar_versions: tuple[tuple[str | None, str | None], ...]
    registry_hash: str | None
    is_projected: bool
    warnings: tuple[str, ...]
    unknown_publication: str

    def __bool__(self):
        raise TypeError(
            "Read HistoricalArithmeticResult.value explicitly to retain historical assumptions."
        )


class HistoricalCalendar:
    """Owned calculation resolver; diagnostics are local, bounded and thread-safe."""

    valid_from, valid_to = date.min, date.max

    def __init__(
        self,
        calendar=None,
        *,
        registry=None,
        calendar_id=None,
        version=None,
        as_of=None,
        recorded_as_of=None,
        desk=None,
        unknown_publication="raise",
        allow_projected=False,
    ):
        from .registry import CalendarRegistry
        from .versioning import CalendarVersionHistory

        if (
            unknown_publication not in {"raise", "include_unpublished"}
            or type(allow_projected) is not bool
        ):
            raise ValueError(
                "Select raise/include_unpublished and an explicit Boolean projection policy."
            )
        if isinstance(calendar, str):
            if calendar_id is not None and calendar_id != calendar:
                raise ValueError("Calendar selectors conflict.")
            calendar_id, calendar = calendar, None
        self.history = None
        if isinstance(calendar, CalendarVersionHistory):
            if registry is not None or desk is not None:
                raise ValueError(
                    "CalendarVersionHistory excludes registry and desk selectors."
                )
            if calendar_id is not None and calendar_id != calendar.calendar_id:
                raise ValueError(
                    "CalendarVersionHistory calendar_id conflicts with calendar_id."
                )
            from .serialisation import immutable_copy

            self.history = immutable_copy(calendar)
            calendar_id = self.history.calendar_id
            calendar = None
        else:
            if recorded_as_of is not None:
                raise ValueError("recorded_as_of requires a CalendarVersionHistory.")
            if registry is not None and (
                not isinstance(registry, CalendarRegistry)
                or calendar is not None
                or calendar_id is None
            ):
                raise ValueError(
                    "Identifier lookup requires an explicit registry and excludes a direct calendar."
                )
            if registry is None and (calendar_id is not None or desk is not None):
                raise ValueError(
                    "Calendar identifiers and desk selectors require a registry."
                )
        if calendar is None and registry is None and self.history is None:
            raise TypeError(
                "Historical arithmetic requires an explicit calendar, history, or registry."
            )
        self.registry = None if registry is None else registry.snapshot()
        if calendar is not None:
            from .serialisation import immutable_copy

            try:
                calendar = immutable_copy(calendar)
            except UnsupportedSerialisationError:
                pass
        self.calendar = calendar
        self.calendar_id = calendar_id or getattr(calendar, "calendar_id", None)
        self.version, self.desk = version, desk
        pinned, cutoff = _instant(getattr(calendar, "as_of", None)), _instant(as_of)
        if pinned is not None and cutoff is not None and pinned != cutoff:
            raise HistoricalDataUnavailableError(
                "Calculation cutoff conflicts with the supplied snapshot."
            )
        self.as_of = pinned if cutoff is None else cutoff
        self.recorded_as_of = _instant(recorded_as_of)
        if self.recorded_as_of is not None and self.as_of is None:
            raise ValueError(
                "Recorded-time historical queries require an explicit as_of cutoff."
            )
        self.unknown_publication, self.allow_projected = (
            unknown_publication,
            allow_projected,
        )
        self.is_projected, self.warnings, self.versions = False, set(), set()
        self._cache, self._lock = OrderedDict(), RLock()
        if calendar is not None:
            source = getattr(calendar, "definition", calendar)
            self.valid_from = getattr(source, "valid_from", date.min)
            self.valid_to = getattr(source, "valid_to", None) or date.max

    def _publication(self, value):
        return _instant(
            getattr(value, "published_at", None)
            or getattr(getattr(value, "provenance", None), "published_at", None)
        )

    def _availability(self, publication):
        if self.as_of is None:
            return
        if publication is None:
            if self.unknown_publication == "raise":
                raise HistoricalDataUnavailableError(
                    "Publication timestamp is unknown; select an explicit information-availability policy."
                )
            self.warnings.add(
                "Unknown publication timestamp explicitly included; historical availability is unverified."
            )
        elif publication > self.as_of:
            raise HistoricalDataUnavailableError(
                "Calendar source was not available at the requested as_of."
            )

    def _projected(self, projected):
        if not projected:
            return
        if not self.allow_projected:
            raise UnconfirmedCalendarError(
                "Unconfirmed calendar dates require allow_projected=True."
            )
        self.is_projected = True
        self.warnings.add(
            "Projected or provisional calendar data explicitly authorised."
        )

    def _check_definition_overrides(
        self, definition: CalendarDefinition, day: date
    ) -> CalendarDefinition | CalendarSnapshot:
        if self.as_of is None:
            return definition
        for ov in definition.overrides:
            if ov.effective_date == day and ov.published_at is None:
                self._availability(None)
        if self.unknown_publication == "raise":
            known = tuple(
                ov for ov in definition.overrides if ov.published_at is not None
            )
            if len(known) != len(definition.overrides):
                definition = replace(definition, overrides=known)
        return definition.snapshot(self.as_of)

    def _resolve_history(self, day: date):
        from .enums import CalendarStatus

        recorded_cutoff = self.recorded_as_of
        candidates = []
        for rec in self.history.records:
            ver = rec.version
            if ver.status == CalendarStatus.WITHDRAWN:
                continue
            if self.version is not None and ver.version_id != self.version:
                continue
            if day < ver.effective_from or (
                ver.effective_to is not None and day > ver.effective_to
            ):
                continue
            if recorded_cutoff is not None:
                if ver.recorded_at > recorded_cutoff.value:
                    continue
                if (
                    self.recorded_as_of is not None
                    and ver.superseded_at is not None
                    and ver.superseded_at <= self.recorded_as_of.value
                ):
                    continue
            if (
                self.as_of is not None
                and ver.published_at is not None
                and ver.published_at > self.as_of.value
            ):
                continue
            candidates.append(rec)
        if not candidates:
            raise HistoricalDataUnavailableError(
                "No historical calendar version covers the candidate date at the requested cutoff.",
                calendar_id=self.calendar_id,
                requested_date=day,
            )
        if self.as_of is not None:
            published = [
                rec for rec in candidates if rec.version.published_at is not None
            ]
            unpublished = [
                rec for rec in candidates if rec.version.published_at is None
            ]
            if self.unknown_publication == "raise":
                if unpublished and (not published or self.version is not None):
                    self._availability(None)
                candidates = published
            if not candidates:
                raise HistoricalDataUnavailableError(
                    "No published historical calendar version covers the candidate date at the requested cutoff.",
                    calendar_id=self.calendar_id,
                    requested_date=day,
                )
        epoch = datetime.min.replace(tzinfo=UTC_TZ)
        candidates.sort(
            key=lambda r: (
                r.version.published_at is not None,
                r.version.published_at or epoch,
                r.version.recorded_at,
            )
        )
        selected = candidates[-1]
        if self.as_of is not None and selected.version.published_at is None:
            self._availability(None)
        self._projected(
            selected.version.status
            in (CalendarStatus.PROJECTED, CalendarStatus.PROVISIONAL)
        )
        return self._check_definition_overrides(selected.definition, day)

    def resolve(self, day: date) -> object:
        if type(day) is not date:
            raise TypeError("Historical resolution requires an exact date.")
        with self._lock:
            if day in self._cache:
                view = self._cache.pop(day)
                self._cache[day] = view
                return view
            if self.history is not None:
                view = self._resolve_history(day)
            elif self.registry is not None:
                include = self.unknown_publication == "include_unpublished"
                entry = self.registry._entry(
                    self.calendar_id, self.version, day, self.as_of, include
                )
                self._availability(entry.published_at)
                view = self.registry.get_calendar(
                    self.calendar_id,
                    version=self.version,
                    on_date=day,
                    as_of=self.as_of,
                    desk=self.desk,
                    include_unpublished=include,
                )
            else:
                view = self.calendar
                source = getattr(view, "definition", view)
                # Session schedules carry their own publication records.
                from .sessions import SessionCalendar

                if not isinstance(source, SessionCalendar):
                    self._availability(self._publication(source))
                if (
                    self.version is not None
                    and str(getattr(view, "version", None)) != self.version
                ):
                    raise HistoricalDataUnavailableError(
                        "Requested version differs from the supplied snapshot."
                    )
                if self.as_of is not None:
                    if isinstance(view, CalendarDefinition):
                        view = self._check_definition_overrides(view, day)
                    elif isinstance(view, CalendarSnapshot):
                        for ov in view.definition.overrides:
                            if ov.effective_date == day and ov.published_at is None:
                                self._availability(None)
                    elif callable(getattr(view, "_at", None)):
                        view = view._at(self.as_of)
            source = getattr(view, "definition", view)
            if (
                isinstance(source, CalendarDefinition)
                and self.as_of is not None
                and self.registry is not None
            ):
                for ov in source.overrides:
                    if ov.effective_date == day and ov.published_at is None:
                        self._availability(None)
            if (
                not getattr(source, "valid_from", date.min)
                <= day
                <= (getattr(source, "valid_to", None) or date.max)
            ):
                raise HistoricalDataUnavailableError(
                    "Historical calendar coverage does not include the candidate date."
                )
            from .enums import CalendarStatus

            status = getattr(getattr(source, "provenance", None), "status", None)
            self._projected(
                status in (CalendarStatus.PROJECTED, CalendarStatus.PROVISIONAL)
            )
            from .holidays import HolidayCalendar, holiday_coverage

            if isinstance(source, HolidayCalendar):
                if day == date.max:
                    raise HistoricalDataUnavailableError(
                        "Holiday coverage requires a representable exclusive date boundary."
                    )
                proof = holiday_coverage(
                    source, day, day + timedelta(days=1), as_of=self.as_of
                )
                if not proof.complete:
                    raise HistoricalDataUnavailableError(
                        "Historical holiday coverage is incomplete."
                    )
                if not proof.confirmed:
                    if self.as_of is not None:
                        self._projected(True)
                    else:
                        self.is_projected = True
                        self.warnings.add(
                            "Synthetic or unverified holiday coverage used without as_of confirmation."
                        )
            self.versions.add(
                (
                    getattr(view, "calendar_id", self.calendar_id),
                    getattr(view, "version", self.version),
                )
            )
            self._cache[day] = view
            if len(self._cache) > 4096:
                self._cache.popitem(last=False)
            return view

    def _historical_validate(self, day):
        self.resolve(day)

    def is_business_day(self, day):
        return self._call(day, "is_business_day")

    def is_holiday(self, day):
        return self._call(day, "is_holiday")

    def is_settlement_day(self, day):
        return self._call(day, "is_settlement_day")

    def _call(self, day, method):
        view = self.resolve(day)
        value = getattr(view, method)(day)
        if type(value) is not bool:
            raise TypeError("Historical calendar predicates must return actual bools.")
        return value

    def weekmask_for_date(self, day):
        from .types import WeekMask

        view = self.resolve(day)
        source = getattr(view, "definition", view)
        method = getattr(
            view, "weekmask_for_date", getattr(source, "weekmask_for_date", None)
        )
        return WeekMask.from_spec(
            method(day)
            if callable(method)
            else getattr(view, "weekmask", getattr(source, "weekmask", None))
        )

    def session_for_date(self, day, *, as_of=None):
        if as_of is not None and _instant(as_of) != self.as_of:
            raise HistoricalDataUnavailableError(
                "Session cutoff conflicts with historical arithmetic."
            )
        from .enums import CalendarStatus
        from .sessions import SessionCalendar, SessionSchedule, get_session

        view = self.resolve(day)
        source = getattr(view, "definition", view)
        if isinstance(source, CalendarDefinition):
            if not source.session_templates:
                raise TypeError(
                    "Historical trading arithmetic requires a session calendar."
                )
            business = view if isinstance(view, CalendarSnapshot) else source
            amendments = (
                view.effective_overrides
                if isinstance(view, CalendarSnapshot)
                else source.overrides
            )
            templates = source.session_templates
            for amendment in amendments:
                if (
                    amendment.effective_date == day
                    and amendment.session_overrides is not None
                ):
                    templates = amendment.session_overrides
            cal = SessionCalendar(
                source.calendar_id,
                source.timezone,
                (
                    SessionSchedule(
                        templates, version=source.version, provenance=source.provenance
                    ),
                ),
                business_calendar=business,
                valid_from=source.valid_from,
                valid_to=source.valid_to or date.max,
            )
            return get_session(cal, day, as_of=self.as_of)
        if not isinstance(source, SessionCalendar):
            provider = getattr(view, "session_for_date", None)
            if callable(provider):
                return (
                    provider(day)
                    if self.as_of is None
                    else provider(day, as_of=self.as_of)
                )
            raise TypeError(
                "Historical trading arithmetic requires a session calendar."
            )
        cutoff = self.as_of

        def visible(item):
            publication = self._publication(item)
            if publication is None:
                self._availability(None)
                return True
            return cutoff is None or publication <= cutoff

        schedules = tuple(
            item
            for item in source.schedules
            if item.effective_from <= day
            and (item.effective_to is None or day < item.effective_to)
            and visible(item.provenance)
        )
        notices = tuple(
            item
            for item in source.overrides
            if item.trade_date == day and visible(item.provenance)
        )
        scoped = replace(source, schedules=schedules, overrides=notices)
        session = get_session(scoped, day)
        status_sources = tuple(item.provenance for item in notices) or tuple(
            item.provenance for item in schedules
        )
        self._projected(
            any(
                item.status in (CalendarStatus.PROJECTED, CalendarStatus.PROVISIONAL)
                for item in status_sources
            )
        )
        return session

    def session_for_timestamp(self, timestamp, *, as_of=None):
        if as_of is not None and _instant(as_of) != self.as_of:
            raise HistoricalDataUnavailableError(
                "Session cutoff conflicts with historical arithmetic."
            )
        stamp = _instant(timestamp)
        civil = stamp.value.date()
        for candidate in (civil - timedelta(days=1), civil, civil + timedelta(days=1)):
            if not date.min <= candidate <= date.max:
                continue
            try:
                session = self.session_for_date(candidate)
            except HistoricalDataUnavailableError:
                if candidate == civil:
                    raise
                continue
            if session is not None and session.open_time <= stamp < session.close_time:
                return session
        return None

    def is_trading_day(self, day):
        from .sessions import get_session_intervals

        session = self.session_for_date(day)
        return session is not None and bool(
            get_session_intervals(session, permission="execution")
        )

    def _registry_or_history_hash(self) -> str | None:
        if self.registry is not None:
            return self.registry.registry_hash()
        if self.history is not None:
            from hashlib import sha256

            from .serialisation import dumps

            return sha256(dumps(self.history).encode("utf-8")).hexdigest()
        return None

    def report(self, value):
        with self._lock:
            return HistoricalArithmeticResult(
                value,
                self.as_of,
                tuple(
                    sorted(
                        self.versions,
                        key=lambda pair: tuple(
                            "" if item is None else item for item in pair
                        ),
                    )
                ),
                self._registry_or_history_hash(),
                self.is_projected,
                tuple(sorted(self.warnings)),
                self.unknown_publication,
            )


def bind_calendar(calendar=None, **context):
    if isinstance(calendar, HistoricalCalendar):
        if (
            context.get("as_of") is not None
            and _instant(context["as_of"]) != calendar.as_of
        ):
            raise HistoricalDataUnavailableError(
                "Conflicting historical calculation cutoffs."
            )
        return calendar
    return HistoricalCalendar(calendar, **context)


_CONTEXT_KEYS = {
    "registry",
    "calendar_id",
    "version",
    "as_of",
    "recorded_as_of",
    "desk",
    "unknown_publication",
    "allow_projected",
}


def historical_arithmetic(function):
    """Add context handling at the public boundary without changing scalar loops."""
    parameters = signature(function)
    target_date_param = (
        "day"
        if "day" in parameters.parameters
        else "anchor"
        if "anchor" in parameters.parameters
        else None
    )

    @wraps(function)
    def calculate(*args, **kwargs):
        if "date" in kwargs and target_date_param is not None:
            if target_date_param in kwargs or (
                args and next(iter(parameters.parameters)) == target_date_param
            ):
                raise TypeError(f"Supply {target_date_param} or date, not both.")
            kwargs[target_date_param] = kwargs.pop("date")
        explicit = bool(_CONTEXT_KEYS.intersection(kwargs))
        return_result = kwargs.pop("return_result", False)
        if type(return_result) is not bool:
            raise TypeError("return_result must be a bool.")
        context = {
            key: kwargs.pop(key) for key in tuple(kwargs) if key in _CONTEXT_KEYS
        }
        if not explicit and not return_result:
            # Fast path unless calendar is an un-bound CalendarVersionHistory.
            from .versioning import CalendarVersionHistory

            bound_check = parameters.bind(*args, **kwargs)
            cal_arg = bound_check.arguments.get("calendar")
            if not isinstance(cal_arg, CalendarVersionHistory):
                return function(*args, **kwargs)
            bound = bound_check
        else:
            bound = parameters.bind(*args, **kwargs)
        calendar = bound.arguments.get("calendar")
        resolver = bind_calendar(calendar, **context)
        bound.arguments["calendar"] = resolver
        value = function(*bound.args, **bound.kwargs)
        if isinstance(value, HistoricalArithmeticResult):
            value = value.value
        report = resolver.report(value)
        return (
            report if return_result or report.is_projected or report.warnings else value
        )

    return calculate


__all__ = (
    "HistoricalArithmeticResult",
    "HistoricalCalendar",
    "bind_calendar",
    "historical_arithmetic",
)
