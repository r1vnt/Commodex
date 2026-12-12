"""Immutable calculation assumptions and strict-default audited calendar queries.

Raw calendar primitives remain explicit arithmetic/building blocks. CalendarCalculator
and ConfiguredCalendar.calculate are policy-enforcing production entry points.
Research and legacy never invent a fallback: an alternate pinned calendar and a
rationale must be supplied. No system-clock dependency or process-wide mutable mode.
"""

from __future__ import annotations

import json
import warnings
from calendar import monthrange
from collections.abc import Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, fields, replace
from datetime import date, datetime, timedelta
from enum import Enum
from hashlib import sha256

from .enums import (
    AmbiguousTimePolicy,
    BusinessDayConvention,
    CalculationPolicy,
    CalendarStatus,
    CalendarVerificationPolicy,
    EndOfMonthPolicy,
    HolidayObservance,
    NonexistentTimePolicy,
    SessionState,
    VerificationStatus,
)
from .enums import MissingDataPolicy as MissingDataAction
from .exceptions import (
    CalendarCoverageError,
    ConflictingOverrideError,
    DateOutOfRangeError,
    HistoricalDataUnavailableError,
    HolidayDataUnavailableError,
    InvalidConfigurationError,
    InvalidDateRuleError,
    MissingReferenceDataError,
    SessionDataUnavailableError,
    UnconfirmedCalendarError,
    UnknownCalendarError,
)
from .types import CalendarProvenance, TradingSession, UTCTimestamp


def _choice(value, choices):
    if not isinstance(value, str) or value not in choices:
        raise InvalidConfigurationError(f"Expected one of {sorted(choices)}.")


def _bool(value):
    if type(value) is not bool:
        raise InvalidConfigurationError("Policy flags must be bool.")


def _int(value, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        raise InvalidConfigurationError(f"Expected an integer in {lower}..{upper}.")


def _text(value):
    if type(value) is not str or not value.strip() or len(value) > 4096:
        raise InvalidConfigurationError(
            "Policy text must be a nonempty string of at most 4096 characters."
        )


def _enum(obj, name, enum):
    try:
        object.__setattr__(obj, name, enum.from_wire(getattr(obj, name)))
    except (ValueError, TypeError) as error:
        raise InvalidConfigurationError(str(error), cause=error) from error


def _sequence(value):
    if not isinstance(value, (tuple, list)):
        raise InvalidConfigurationError("Expected a policy sequence.")
    return tuple(value)


@dataclass(frozen=True, slots=True)
class BusinessDayPolicy:
    adjustment: BusinessDayConvention = BusinessDayConvention.FOLLOWING
    zero_offset: str = "raise"
    include_start: bool = True
    include_end: bool = False
    tie_break: str = "following"
    max_search_days: int = 366

    def __post_init__(self):
        _enum(self, "adjustment", BusinessDayConvention)
        _choice(self.zero_offset, {"raise", *BusinessDayConvention.wire_values()})
        _bool(self.include_start)
        _bool(self.include_end)
        _choice(self.tie_break, {"following", "preceding"})
        _int(self.max_search_days, 1, 366)


@dataclass(frozen=True, slots=True)
class TimezonePolicy:
    ambiguous: AmbiguousTimePolicy = AmbiguousTimePolicy.RAISE
    nonexistent: NonexistentTimePolicy = NonexistentTimePolicy.RAISE

    def __post_init__(self):
        _enum(self, "ambiguous", AmbiguousTimePolicy)
        _enum(self, "nonexistent", NonexistentTimePolicy)


@dataclass(frozen=True, slots=True)
class HolidayPolicy:
    observance: HolidayObservance = HolidayObservance.NONE
    collisions: str = "resolve_substitutes"

    def __post_init__(self):
        _enum(self, "observance", HolidayObservance)
        _choice(self.collisions, {"raise", "resolve_substitutes"})
        if self.observance == HolidayObservance.CUSTOM:
            raise InvalidConfigurationError(
                "Custom holiday callbacks belong to registered rules, not policy data."
            )


@dataclass(frozen=True, slots=True)
class SessionPolicy:
    permission: str = "execution"
    states: tuple[SessionState, ...] = tuple(SessionState)
    trade_date_mapping: str = "envelope"

    def __post_init__(self):
        _choice(self.permission, {"execution", "order_entry", "order_cancel"})
        object.__setattr__(
            self,
            "states",
            tuple(SessionState.from_wire(s) for s in _sequence(self.states)),
        )
        if len(set(self.states)) != len(self.states):
            raise InvalidConfigurationError("Session states must be unique.")
        _choice(self.trade_date_mapping, {"envelope", "segments"})


@dataclass(frozen=True, slots=True)
class MissingDataPolicy:
    action: MissingDataAction = MissingDataAction.RAISE
    fallback_id: str | None = None
    fallback_version: str | None = None
    rationale: str | None = None

    def __post_init__(self):
        _enum(self, "action", MissingDataAction)
        if self.action == MissingDataAction.EXPLICITLY_PERMITTED_FALLBACK:
            for value in (self.fallback_id, self.fallback_version, self.rationale):
                _text(value)
        elif self.action != MissingDataAction.RAISE or any(
            v is not None
            for v in (self.fallback_id, self.fallback_version, self.rationale)
        ):
            raise InvalidConfigurationError(
                "Use raise or a documented, pinned fallback; batch masking is a separate policy."
            )


@dataclass(frozen=True, slots=True)
class ProjectionPolicy:
    allow_unconfirmed: bool = False
    authorisation_id: str | None = None

    def __post_init__(self):
        _bool(self.allow_unconfirmed)
        if self.authorisation_id is not None:
            _text(self.authorisation_id)
            if not self.allow_unconfirmed:
                raise InvalidConfigurationError(
                    "Projection authorisation requires allow_unconfirmed."
                )


@dataclass(frozen=True, slots=True)
class HistoricalPolicy:
    require_as_of: bool = True
    require_version: bool = True
    require_publication: bool = True
    on_missing: str = "raise"

    def __post_init__(self):
        for value in (
            self.require_as_of,
            self.require_version,
            self.require_publication,
        ):
            _bool(value)
        _choice(self.on_missing, {"raise", "warn_and_record", "compatibility"})


@dataclass(frozen=True, slots=True)
class OverridePolicy:
    precedence: tuple[str, ...] = ("base", "global", "desk")
    reject_unresolved: bool = True

    def __post_init__(self):
        object.__setattr__(self, "precedence", _sequence(self.precedence))
        if len(self.precedence) != 3 or set(self.precedence) != {
            "base",
            "global",
            "desk",
        }:
            raise InvalidConfigurationError(
                "Override precedence must list base, global and desk exactly once."
            )
        _bool(self.reject_unresolved)
        if not self.reject_unresolved:
            raise InvalidConfigurationError(
                "Unresolved override conflicts cannot be permitted in any calculation mode."
            )


@dataclass(frozen=True, slots=True)
class DateOverflowPolicy:
    action: str = "raise"

    def __post_init__(self):
        _choice(self.action, {"raise", "clamp"})


@dataclass(frozen=True, slots=True)
class MonthEndPolicy:
    alignment: EndOfMonthPolicy = EndOfMonthPolicy.CLAMP

    def __post_init__(self):
        _enum(self, "alignment", EndOfMonthPolicy)


@dataclass(frozen=True, slots=True)
class RecurrencePolicy:
    invalid_date: str = "raise"

    def __post_init__(self):
        _choice(self.invalid_date, {"raise", "skip", "clamp"})


@dataclass(frozen=True, slots=True)
class CachePolicy:
    enabled: bool = True
    max_entries: int = 1024
    invalidate_on_change: bool = True

    def __post_init__(self):
        _bool(self.enabled)
        _bool(self.invalidate_on_change)
        _int(self.max_entries, 1 if self.enabled else 0, 100_000)
        if not self.invalidate_on_change:
            raise InvalidConfigurationError(
                "Calendar mutations must invalidate cached calculations."
            )

    def registry_options(self):
        return {"cache_max_entries": self.max_entries if self.enabled else 0}


@dataclass(frozen=True, slots=True)
class SerialisationPolicy:
    schema_version: str = "1.0"
    compatible_versions: tuple[str, ...] = ("1.0",)
    unknown_fields: str = "raise"

    def __post_init__(self):
        _choice(self.schema_version, {"1.0"})
        object.__setattr__(
            self, "compatible_versions", _sequence(self.compatible_versions)
        )
        if not self.compatible_versions or any(
            v not in {"0.9", "1.0"} for v in self.compatible_versions
        ):
            raise InvalidConfigurationError("Unsupported policy compatibility version.")
        _choice(self.unknown_fields, {"raise", "ignore"})


@dataclass(frozen=True, slots=True)
class BatchErrorPolicy:
    action: str = "raise"

    def __post_init__(self):
        _choice(self.action, {"raise", "collect", "mask"})


@dataclass(frozen=True, slots=True)
class VerificationPolicy:
    minimum_status: VerificationStatus = VerificationStatus.INDEPENDENTLY_VERIFIED
    allow_synthetic: bool = False
    require_source_version: bool = True

    def __post_init__(self):
        _enum(self, "minimum_status", VerificationStatus)
        _bool(self.allow_synthetic)
        _bool(self.require_source_version)
        if self.minimum_status in {
            VerificationStatus.SYNTHETIC,
            VerificationStatus.CONFLICTING,
            VerificationStatus.STALE,
            VerificationStatus.UNSUPPORTED,
            VerificationStatus.SUPERSEDED,
        }:
            raise InvalidConfigurationError(
                f"{self.minimum_status.value!r} is a provenance/lifecycle category, not a minimum verification tier."
            )


_SECTIONS = {
    "business_day": BusinessDayPolicy,
    "timezone": TimezonePolicy,
    "holiday": HolidayPolicy,
    "session": SessionPolicy,
    "missing_data": MissingDataPolicy,
    "projection": ProjectionPolicy,
    "historical": HistoricalPolicy,
    "override": OverridePolicy,
    "date_overflow": DateOverflowPolicy,
    "month_end": MonthEndPolicy,
    "recurrence": RecurrencePolicy,
    "cache": CachePolicy,
    "serialisation": SerialisationPolicy,
    "batch_error": BatchErrorPolicy,
    "verification": VerificationPolicy,
}


POLICY_CONFIGURATION_KEYS = frozenset(
    {
        "schema_version",
        "mode",
        "require_provenance",
        "compatibility_notes",
        "ambiguous_time",
        "nonexistent_time",
        *_SECTIONS,
    }
)


def validate_policy_patch(payload, *, strict=True):
    """Validate partial inheritance patches without prematurely applying defaults."""
    if not isinstance(payload, Mapping):
        raise InvalidConfigurationError("Policies require a mapping.")
    if strict and set(payload) - POLICY_CONFIGURATION_KEYS:
        raise InvalidConfigurationError("Unknown calculation policy fields.")
    result = {
        key: value for key, value in payload.items() if key in POLICY_CONFIGURATION_KEYS
    }
    for name, cls in _SECTIONS.items():
        if name in result and isinstance(result[name], Mapping):
            allowed = {f.name for f in fields(cls)}
            if strict and set(result[name]) - allowed:
                raise InvalidConfigurationError(f"Unknown {name} policy fields.")
            result[name] = {
                key: value for key, value in result[name].items() if key in allowed
            }
    return result


@dataclass(frozen=True, slots=True)
class CalculationPolicies:
    mode: CalculationPolicy = CalculationPolicy.STRICT
    business_day: BusinessDayPolicy = field(default_factory=BusinessDayPolicy)
    timezone: TimezonePolicy = field(default_factory=TimezonePolicy)
    holiday: HolidayPolicy = field(default_factory=HolidayPolicy)
    session: SessionPolicy = field(default_factory=SessionPolicy)
    missing_data: MissingDataPolicy = field(default_factory=MissingDataPolicy)
    projection: ProjectionPolicy = field(default_factory=ProjectionPolicy)
    historical: HistoricalPolicy = field(default_factory=HistoricalPolicy)
    override: OverridePolicy = field(default_factory=OverridePolicy)
    date_overflow: DateOverflowPolicy = field(default_factory=DateOverflowPolicy)
    month_end: MonthEndPolicy = field(default_factory=MonthEndPolicy)
    recurrence: RecurrencePolicy = field(default_factory=RecurrencePolicy)
    cache: CachePolicy = field(default_factory=CachePolicy)
    serialisation: SerialisationPolicy = field(default_factory=SerialisationPolicy)
    batch_error: BatchErrorPolicy = field(default_factory=BatchErrorPolicy)
    verification: VerificationPolicy = field(default_factory=VerificationPolicy)
    require_provenance: bool = True
    compatibility_notes: tuple[str, ...] = ()

    def __post_init__(self):
        _enum(self, "mode", CalculationPolicy)
        for name, cls in _SECTIONS.items():
            if not isinstance(getattr(self, name), cls):
                raise InvalidConfigurationError(f"{name} requires {cls.__name__}.")
        _bool(self.require_provenance)
        object.__setattr__(
            self, "compatibility_notes", _sequence(self.compatibility_notes)
        )
        for note in self.compatibility_notes:
            _text(note)
        if self.mode != CalculationPolicy.LEGACY and not self.require_provenance:
            raise InvalidConfigurationError(
                "Strict and research calculations require provenance."
            )
        if self.mode == CalculationPolicy.LEGACY and not self.compatibility_notes:
            raise InvalidConfigurationError(
                "Legacy conventions require documented compatibility notes."
            )
        if self.mode == CalculationPolicy.STRICT:
            if (
                self.missing_data.action != MissingDataAction.RAISE
                or self.historical.on_missing != "raise"
            ):
                raise InvalidConfigurationError(
                    "Strict calculations cannot fall back on missing calendars/history."
                )
            if self.timezone != TimezonePolicy():
                raise InvalidConfigurationError(
                    "Strict calculations reject ambiguous and nonexistent local times."
                )
            if (
                self.projection.allow_unconfirmed
                and self.projection.authorisation_id is None
            ):
                raise InvalidConfigurationError(
                    "Strict projection use requires explicit authorisation."
                )
        if (
            self.historical.on_missing == "compatibility"
            and self.mode != CalculationPolicy.LEGACY
        ):
            raise InvalidConfigurationError(
                "Historical compatibility behaviour requires legacy mode."
            )


STRICT = CalculationPolicies()
RESEARCH = CalculationPolicies(
    mode="research",
    projection=ProjectionPolicy(True),
    historical=HistoricalPolicy(
        require_version=False, require_publication=False, on_missing="warn_and_record"
    ),
    verification=VerificationPolicy(
        "unverified", allow_synthetic=True, require_source_version=False
    ),
)
LEGACY = CalculationPolicies(
    mode="legacy",
    business_day=BusinessDayPolicy(zero_offset="unadjusted"),
    timezone=TimezonePolicy("earlier", "shift_forward"),
    historical=HistoricalPolicy(False, False, False, "compatibility"),
    verification=VerificationPolicy("unverified", True, False),
    require_provenance=False,
    compatibility_notes=(
        "Repeated times use the earlier occurrence; skipped times shift forward.",
        "No missing-data fallback is assumed; configure an alternate version and rationale.",
    ),
)
_CURRENT = ContextVar("commodex_calendar_calculation_policies", default=STRICT)


def policy_profile(mode="strict", **changes):
    base = {
        CalculationPolicy.STRICT: STRICT,
        CalculationPolicy.RESEARCH: RESEARCH,
        CalculationPolicy.LEGACY: LEGACY,
    }[CalculationPolicy.from_wire(mode)]
    return replace(base, **changes)


def current_policies():
    return _CURRENT.get()


@contextmanager
def using_policies(policies):
    profile = policy_profile(policies) if isinstance(policies, str) else policies
    if not isinstance(profile, CalculationPolicies):
        raise InvalidConfigurationError(
            "Expected CalculationPolicies or a calculation mode."
        )
    token = _CURRENT.set(profile)
    try:
        yield profile
    finally:
        _CURRENT.reset(token)


def _wire(value):
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, tuple):
        return [_wire(item) for item in value]
    if isinstance(value, CalculationPolicies) or type(value) in _SECTIONS.values():
        return {f.name: _wire(getattr(value, f.name)) for f in fields(value)}
    return value


def policies_to_dict(policies):
    if not isinstance(policies, CalculationPolicies):
        raise InvalidConfigurationError("Expected CalculationPolicies.")
    return {"schema_version": policies.serialisation.schema_version, **_wire(policies)}


def policy_hash(policies):
    return sha256(
        json.dumps(
            policies_to_dict(policies), sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()


def policies_from_dict(payload, *, serialisation=None):
    serialisation = SerialisationPolicy() if serialisation is None else serialisation
    if not isinstance(serialisation, SerialisationPolicy) or not isinstance(
        payload, Mapping
    ):
        raise InvalidConfigurationError(
            "Policy documents require a mapping and SerialisationPolicy."
        )
    data = dict(payload)
    if data.pop("schema_version", "1.0") not in serialisation.compatible_versions:
        raise InvalidConfigurationError("Unsupported policy schema version.")
    timezone = data.get("timezone", {})
    if not isinstance(timezone, Mapping):
        raise InvalidConfigurationError("timezone requires a policy mapping.")
    timezone = dict(timezone)
    for old, new in (
        ("ambiguous_time", "ambiguous"),
        ("nonexistent_time", "nonexistent"),
    ):
        if old in data:
            if new in timezone:
                raise InvalidConfigurationError(
                    "Conflicting flat and nested timezone policies."
                )
            timezone[new] = data.pop(old)
    if timezone:
        data["timezone"] = timezone
    if isinstance(data.get("missing_data"), str):
        data["missing_data"] = {"action": data["missing_data"]}
    known = {f.name for f in fields(CalculationPolicies)}
    if set(data) - known and serialisation.unknown_fields == "raise":
        raise InvalidConfigurationError("Unknown calculation policy fields.")
    data = {key: value for key, value in data.items() if key in known}
    mode = data.pop("mode", "strict")
    for name, cls in _SECTIONS.items():
        if name in data:
            section = data[name]
            if not isinstance(section, Mapping):
                raise InvalidConfigurationError(f"{name} requires a mapping.")
            allowed = {f.name for f in fields(cls)}
            if set(section) - allowed and serialisation.unknown_fields == "raise":
                raise InvalidConfigurationError(f"Unknown {name} policy fields.")
            data[name] = replace(
                getattr(policy_profile(mode), name),
                **{k: v for k, v in section.items() if k in allowed},
            )
    return policy_profile(mode, **data)


def policies_from_json(text, **options):
    if type(text) is not str or len(text.encode()) > 262_144:
        raise InvalidConfigurationError("Policy JSON must be bounded text.")

    def pairs(values):
        result = {}
        for key, value in values:
            if key in result:
                raise InvalidConfigurationError("Duplicate policy JSON field.")
            result[key] = value
        return result

    try:
        return policies_from_dict(json.loads(text, object_pairs_hook=pairs), **options)
    except (json.JSONDecodeError, RecursionError) as error:
        raise InvalidConfigurationError(
            "Malformed policy JSON.", cause=error
        ) from error


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    code: str
    reason: str


@dataclass(frozen=True, slots=True)
class CalculationResult:
    value: object
    calendar_id: str | None
    version: str | None
    as_of: UTCTimestamp | None
    mode: CalculationPolicy
    policy_hash: str
    provenance: tuple[CalendarProvenance, ...]
    decisions: tuple[PolicyDecision, ...]
    registry_hash: str | None = None
    definition_hash: str | None = None
    calendar_versions: tuple[tuple[str, str], ...] = ()

    def to_calendar_result(self, *, calculation_method, **options):
        from .provenance import from_policy_result

        return from_policy_result(
            self, calculation_method=calculation_method, **options
        )


_RANK = {
    VerificationStatus.UNSUPPORTED: 0,
    VerificationStatus.CONFLICTING: 0,
    VerificationStatus.STALE: 0,
    VerificationStatus.SUPERSEDED: 0,
    VerificationStatus.UNVERIFIED: 1,
    VerificationStatus.SYNTHETIC: 1,
    VerificationStatus.SOURCE_CHECKED: 2,
    VerificationStatus.INDEPENDENTLY_VERIFIED: 3,
    VerificationStatus.OFFICIAL_REFERENCE_VERIFIED: 4,
    VerificationStatus.OFFICIALLY_VERIFIED: 4,
}


_BLOCKED_STATUSES = {
    VerificationStatus.CONFLICTING,
    VerificationStatus.STALE,
    VerificationStatus.UNSUPPORTED,
    VerificationStatus.SUPERSEDED,
}


def verification_policy_defaults(
    policy: CalendarVerificationPolicy | str = CalendarVerificationPolicy.STRICT,
) -> VerificationPolicy:
    """Map a four-mode CalendarVerificationPolicy onto a baseline VerificationPolicy."""
    mode = CalendarVerificationPolicy.from_wire(policy)
    if mode == CalendarVerificationPolicy.STRICT:
        return VerificationPolicy(
            minimum_status=VerificationStatus.INDEPENDENTLY_VERIFIED,
            allow_synthetic=False,
            require_source_version=True,
        )
    if mode == CalendarVerificationPolicy.PERMISSIVE:
        return VerificationPolicy(
            minimum_status=VerificationStatus.UNVERIFIED,
            allow_synthetic=True,
            require_source_version=False,
        )
    if mode == CalendarVerificationPolicy.RESEARCH:
        return VerificationPolicy(
            minimum_status=VerificationStatus.UNVERIFIED,
            allow_synthetic=True,
            require_source_version=False,
        )
    return VerificationPolicy(
        minimum_status=VerificationStatus.UNVERIFIED,
        allow_synthetic=True,
        require_source_version=False,
    )


def evaluate_verification_policy(
    provenance_or_status: CalendarProvenance | VerificationStatus | str,
    *,
    policy: CalendarVerificationPolicy | str = CalendarVerificationPolicy.STRICT,
    as_of: UTCTimestamp | datetime | None = None,
    max_age: timedelta | None = None,
    allow_superseded: bool = False,
    calendar_id: str | None = None,
    requested_date: date | None = None,
) -> tuple[PolicyDecision, ...]:
    """Enforce verification tier, freshness, and conflict rules under CalendarVerificationPolicy."""
    mode = CalendarVerificationPolicy.from_wire(policy)
    provenance = (
        provenance_or_status
        if isinstance(provenance_or_status, CalendarProvenance)
        else None
    )
    status = (
        provenance.verification_status
        if provenance is not None
        else VerificationStatus.from_wire(provenance_or_status)
    )
    decisions: list[PolicyDecision] = []
    if status == VerificationStatus.CONFLICTING:
        raise ConflictingOverrideError(
            "Conflicting authoritative reference sources cannot be silently resolved.",
            calendar_id=calendar_id,
            requested_date=requested_date,
        )
    if status == VerificationStatus.UNSUPPORTED:
        raise CalendarCoverageError(
            "Requested convention is unsupported for verified calendar evaluation.",
            calendar_id=calendar_id,
            requested_date=requested_date,
        )
    stale_by_age = False
    if (
        max_age is not None
        and provenance is not None
        and provenance.published_at is not None
        and as_of is not None
    ):
        cutoff = as_of if isinstance(as_of, UTCTimestamp) else UTCTimestamp(as_of)
        if cutoff.value - provenance.published_at.value > max_age:
            stale_by_age = True
    if status == VerificationStatus.STALE or stale_by_age:
        if mode == CalendarVerificationPolicy.PERMISSIVE:
            reason = "Stale reference data permitted with warning under permissive verification policy."
            warnings.warn(reason, RuntimeWarning, stacklevel=2)
            decisions.append(PolicyDecision("stale_reference_permitted", reason))
        else:
            raise UnconfirmedCalendarError(
                "Calendar reference data is stale and cannot be treated as current.",
                calendar_id=calendar_id,
                requested_date=requested_date,
            )
    if status == VerificationStatus.SUPERSEDED and not allow_superseded:
        if mode in (
            CalendarVerificationPolicy.PERMISSIVE,
            CalendarVerificationPolicy.RESEARCH,
        ):
            reason = "Superseded historical version permitted under non-strict verification policy."
            if mode == CalendarVerificationPolicy.PERMISSIVE:
                warnings.warn(reason, RuntimeWarning, stacklevel=2)
            decisions.append(PolicyDecision("superseded_version_permitted", reason))
        else:
            raise UnconfirmedCalendarError(
                "Superseded calendar reference record is rejected in strict verification mode.",
                calendar_id=calendar_id,
                requested_date=requested_date,
            )
    if mode == CalendarVerificationPolicy.STRICT:
        if _RANK[status] < _RANK[VerificationStatus.INDEPENDENTLY_VERIFIED]:
            raise UnconfirmedCalendarError(
                "Strict verification requires independently or officially verified reference data.",
                calendar_id=calendar_id,
                requested_date=requested_date,
            )
    elif mode == CalendarVerificationPolicy.PERMISSIVE:
        if _RANK[status] < _RANK[
            VerificationStatus.INDEPENDENTLY_VERIFIED
        ] and status not in (
            VerificationStatus.STALE,
            VerificationStatus.SUPERSEDED,
        ):
            reason = f"Verification tier {status.value!r} accepted with warning under permissive policy."
            warnings.warn(reason, RuntimeWarning, stacklevel=2)
            decisions.append(PolicyDecision("permissive_verification", reason))
    elif mode == CalendarVerificationPolicy.RESEARCH:
        if status == VerificationStatus.SYNTHETIC:
            decisions.append(
                PolicyDecision(
                    "synthetic_in_research",
                    "Synthetic reference data permitted under research verification policy.",
                )
            )
        elif _RANK[status] < _RANK[VerificationStatus.INDEPENDENTLY_VERIFIED]:
            decisions.append(
                PolicyDecision(
                    "research_verification",
                    f"Unverified/source-checked data ({status.value}) permitted under research policy.",
                )
            )
    elif (
        mode == CalendarVerificationPolicy.SYNTHETIC
        and _RANK[status] < _RANK[VerificationStatus.INDEPENDENTLY_VERIFIED]
    ):
        decisions.append(
            PolicyDecision(
                "synthetic_verification",
                f"Simulated or unverified data ({status.value}) permitted under synthetic policy.",
            )
        )
    return tuple(decisions)


def check_provenance(provenance, *, policies=None, as_of=None):
    profile = current_policies() if policies is None else policies
    if provenance is None:
        if profile.require_provenance:
            raise UnconfirmedCalendarError("Calculation provenance is mandatory.")
        return (
            PolicyDecision(
                "provenance_missing", "Legacy result has no source attribution."
            ),
        )
    if not isinstance(provenance, CalendarProvenance):
        raise TypeError("Expected CalendarProvenance.")
    cutoff = (
        None
        if as_of is None
        else (as_of if isinstance(as_of, UTCTimestamp) else UTCTimestamp(as_of))
    )
    if provenance.status == CalendarStatus.WITHDRAWN:
        raise UnconfirmedCalendarError("Withdrawn calendars cannot be used.")
    if provenance.published_at is None and profile.historical.require_publication:
        raise HistoricalDataUnavailableError("Calendar publication time is required.")
    if (
        cutoff is not None
        and provenance.published_at is not None
        and provenance.published_at > cutoff
    ):
        raise HistoricalDataUnavailableError(
            "Calendar source was unavailable at the as-of instant."
        )
    decisions = []
    if provenance.status not in {CalendarStatus.CONFIRMED, CalendarStatus.REVISED}:
        if not profile.projection.allow_unconfirmed:
            raise UnconfirmedCalendarError(
                "Unconfirmed calendar use is prohibited by projection policy."
            )
        decisions.append(
            PolicyDecision(
                "projection_used",
                profile.projection.authorisation_id
                or "Research projection explicitly permitted; source status retained.",
            )
        )
    verification = profile.verification
    if provenance.verification_status == VerificationStatus.CONFLICTING:
        raise ConflictingOverrideError(
            "Conflicting authoritative reference sources cannot be used."
        )
    if provenance.verification_status in {
        VerificationStatus.STALE,
        VerificationStatus.UNSUPPORTED,
        VerificationStatus.SUPERSEDED,
    } and (
        _RANK[verification.minimum_status] > _RANK[VerificationStatus.UNVERIFIED]
        or not verification.allow_synthetic
    ):
        raise UnconfirmedCalendarError(
            f"Calendar source status {provenance.verification_status.value!r} does not meet reference policy."
        )
    if (
        _RANK[provenance.verification_status] < _RANK[verification.minimum_status]
        or provenance.verification_status == VerificationStatus.SYNTHETIC
        and not verification.allow_synthetic
        or verification.require_source_version
        and not provenance.source_version
    ):
        raise UnconfirmedCalendarError(
            "Calendar source does not meet the minimum reference verification policy."
        )
    if provenance.published_at is None:
        decisions.append(
            PolicyDecision(
                "publication_unknown", "Source publication timestamp is unavailable."
            )
        )
    return tuple(decisions)


def _bind(definition, profile, memo):
    """Bind intraday assumptions without modifying the registered input snapshot."""
    from .composite_calendars import CompositeCalendar
    from .sessions import SessionCalendar

    definition = getattr(definition, "definition", definition)
    key = id(definition)
    if key in memo:
        return memo[key]
    if isinstance(definition, CompositeCalendar):
        definition = replace(
            definition,
            components=tuple(
                replace(c, calendar=_bind(c.calendar, profile, memo))
                for c in definition.components
            ),
            date_basis=replace(
                definition.date_basis,
                ambiguous=profile.timezone.ambiguous,
                nonexistent=profile.timezone.nonexistent,
            ),
        )
    elif isinstance(definition, SessionCalendar):
        definition = replace(
            definition,
            ambiguous=profile.timezone.ambiguous,
            nonexistent=profile.timezone.nonexistent,
        )
    elif callable(getattr(definition, "with_calculation_policies", None)):
        definition = definition.with_calculation_policies(profile)
    memo[key] = definition
    return definition


def _sources(
    definition: object, day: date, anchor: UTCTimestamp | None = None
) -> tuple[CalendarProvenance | None, ...]:
    from .composite_calendars import CompositeCalendar
    from .sessions import SessionCalendar

    definition = getattr(definition, "definition", definition)
    if isinstance(definition, CompositeCalendar):
        from .timezones import get_timezone, localise

        instant_basis = definition.date_basis.mode == "anchor_instant"
        if instant_basis and anchor is None:
            basis = definition.date_basis
            anchor = localise(
                datetime.combine(day, basis.anchor_time),
                basis.timezone,
                ambiguous=basis.ambiguous,
                nonexistent=basis.nonexistent,
            )
        result = []
        for component in definition.components:
            if instant_basis and component.timezone is None:
                raise InvalidConfigurationError(
                    "Instant-based policy queries require component timezones."
                )
            mapped = (
                anchor.value.astimezone(get_timezone(component.timezone)).date()
                if instant_basis
                else day
            )
            result.extend(
                _sources(component.calendar, mapped, anchor if instant_basis else None)
            )
        return tuple(result)
    if isinstance(definition, SessionCalendar):
        active = [
            s
            for s in definition.schedules
            if s.effective_from <= day
            and (s.effective_to is None or day < s.effective_to)
        ]
        if not active:
            return (None,)
        selected = max(
            active,
            key=lambda s: (
                ""
                if s.provenance.published_at is None
                else s.provenance.published_at.value.isoformat(),
                s.effective_from,
            ),
        )
        return (selected.provenance,)
    return (getattr(definition, "provenance", None),)


_MISSING = (
    UnknownCalendarError,
    HistoricalDataUnavailableError,
    HolidayDataUnavailableError,
    SessionDataUnavailableError,
    CalendarCoverageError,
    DateOutOfRangeError,
    MissingReferenceDataError,
)


@dataclass(frozen=True, slots=True)
class CalendarCalculator:
    registry: object
    policies: CalculationPolicies | None = None

    def __post_init__(self):
        from .registry import CalendarRegistry

        if (
            not isinstance(self.registry, CalendarRegistry)
            or self.policies is not None
            and not isinstance(self.policies, CalculationPolicies)
        ):
            raise InvalidConfigurationError(
                "CalendarCalculator requires a registry and an optional immutable policy profile."
            )

    def calculate(
        self,
        calendar_id,
        day,
        *,
        operation="is_business_day",
        version=None,
        as_of=None,
        desk=None,
        end=None,
        offset=0,
        audit=False,
        max_trace_steps=10_000,
    ):
        _bool(audit)
        _int(max_trace_steps, 1, 100_000)
        profile = current_policies() if self.policies is None else self.policies
        if type(day) is not date:
            raise TypeError("Calendar calculations require a date.")
        if operation not in {
            "is_business_day",
            "is_holiday",
            "is_settlement_day",
            "is_trading_day",
            "session_for_date",
            "adjust_business_day",
            "add_business_days",
            "business_days_between",
            "add_calendar_months",
            "session_duration",
        }:
            raise InvalidConfigurationError("Unknown calendar calculation operation.")
        if (
            profile.historical.require_as_of
            and as_of is None
            or profile.historical.require_version
            and version is None
        ):
            raise HistoricalDataUnavailableError(
                "Explicit as-of and pinned version context is required by historical policy."
            )
        cutoff = (
            None
            if as_of is None
            else (as_of if isinstance(as_of, UTCTimestamp) else UTCTimestamp(as_of))
        )
        snapshot = self.registry.snapshot(**profile.cache.registry_options())
        decisions, sources = [], ()
        requested, requested_version = calendar_id, version
        fallback = False
        while True:
            try:
                view = snapshot.get_calendar(
                    calendar_id,
                    version=version,
                    on_date=day,
                    as_of=cutoff,
                    desk=desk,
                    include_unpublished=not profile.historical.require_publication,
                )
                view = replace(view, definition=_bind(view.definition, profile, {}))
                sources = list(_sources(view.definition, day))
                for source in sources:
                    decisions.extend(
                        check_provenance(source, policies=profile, as_of=cutoff)
                    )
                source_count = len(sources)
                traversal = _PolicyTraversal(
                    snapshot,
                    calendar_id,
                    version,
                    cutoff,
                    desk,
                    profile,
                    sources,
                    decisions,
                    record_dates=audit,
                )
                observed = (
                    _ObservedCalendar(traversal, max_trace_steps) if audit else None
                )
                value = _execute(
                    traversal if observed is None else observed,
                    operation,
                    day,
                    end,
                    offset,
                    profile,
                    sources,
                )
                if isinstance(value, TradingSession):
                    sources.append(value.provenance)
                for source in sources[source_count:]:
                    decisions.extend(
                        check_provenance(source, policies=profile, as_of=cutoff)
                    )
                break
            except _MISSING as error:
                historical = (
                    isinstance(error, HistoricalDataUnavailableError)
                    or isinstance(error, UnknownCalendarError)
                    and requested_version is not None
                    and snapshot.has_calendar(requested)
                )
                missing = profile.missing_data
                if (
                    fallback
                    or missing.action != MissingDataAction.EXPLICITLY_PERMITTED_FALLBACK
                    or historical
                    and profile.historical.on_missing == "raise"
                ):
                    raise
                calendar_id, version, fallback = (
                    missing.fallback_id,
                    missing.fallback_version,
                    True,
                )
                reason = f"{requested}@{requested_version} -> {calendar_id}@{version}: {missing.rationale}"
                decisions.append(
                    PolicyDecision(
                        "historical_fallback"
                        if historical
                        else "missing_data_fallback",
                        reason,
                    )
                )
                if historical and profile.historical.on_missing == "warn_and_record":
                    warnings.warn(reason, RuntimeWarning, stacklevel=2)
        result = CalculationResult(
            value,
            view.calendar_id,
            view.version,
            cutoff,
            profile.mode,
            policy_hash(profile),
            tuple(dict.fromkeys(source for source in sources if source is not None)),
            tuple(dict.fromkeys(decisions)),
            view.registry_hash,
            view.definition_hash,
            tuple(sorted(traversal.versions)),
        )
        if audit:
            from .provenance import CalculationStep, from_policy_result

            ids = tuple(dict.fromkeys(source.source_id for source in result.provenance))
            steps = tuple(
                CalculationStep(
                    index,
                    "calendar_read." + name,
                    {"args": args, "kwargs": kwargs},
                    output=output,
                    calendar_id=view.calendar_id,
                    calendar_version=traversal.date_versions.get(args[0], view.version)
                    if args and type(args[0]) is date
                    else view.version,
                    source_ids=ids,
                )
                for index, (name, args, kwargs, output) in enumerate(observed.calls)
            )
            dates = {
                args[0]
                for _, args, _, _ in observed.calls
                if args and type(args[0]) is date
            }
            selected = tuple(
                getattr(
                    view.definition,
                    "overrides",
                    getattr(view.definition, "notices", ()),
                )
            )
            amendment_decisions = []
            for registration in snapshot._state.overrides.values():
                candidate = registration.override
                publication = getattr(candidate, "published_at", None) or getattr(
                    getattr(candidate, "provenance", None), "published_at", None
                )
                publication = (
                    None
                    if publication is None
                    else (
                        publication
                        if isinstance(publication, UTCTimestamp)
                        else UTCTimestamp(publication)
                    )
                )
                effective = getattr(
                    candidate,
                    "effective_date",
                    getattr(
                        candidate,
                        "trade_date",
                        getattr(candidate, "observed_date", None),
                    ),
                )
                if (registration.calendar_id, registration.version) != (
                    view.calendar_id,
                    view.version,
                ) or effective not in dates:
                    continue
                if cutoff is not None and (publication is None or publication > cutoff):
                    continue  # Never disclose future notices in an as-of audit.
                included = candidate in selected
                amendment_decisions.append(
                    {
                        "amendment_id": registration.override_id,
                        "desk": registration.desk,
                        "published_at": publication,
                        "content_hash": registration.checksum,
                        "status": "applied" if included else "rejected",
                        "reason": "included_in_materialized_calendar"
                        if included
                        else "excluded_by_calendar_scope_or_precedence",
                    }
                )
            zone = getattr(
                view.definition,
                "timezone",
                getattr(getattr(view.definition, "date_basis", None), "timezone", None),
            )
            return from_policy_result(
                result,
                calculation_method=operation,
                inputs={
                    "requested_calendar_id": requested,
                    "requested_version": requested_version,
                    "day": day,
                    "end": end,
                    "offset": offset,
                },
                parameters={"policies": policies_to_dict(profile)},
                timezone=zone,
                amendment_decisions=amendment_decisions,
                calculation_steps=steps,
            )
        return result

    def calculate_audited(self, calendar_id, day, **options):
        return self.calculate(calendar_id, day, audit=True, **options)


class _PolicyTraversal:
    """Resolve effective versions/provenance on every primitive date read."""

    valid_from, valid_to = date.min, date.max

    def __init__(
        self,
        registry,
        identifier,
        version,
        cutoff,
        desk,
        profile,
        sources,
        decisions,
        *,
        record_dates=False,
    ):
        from collections import OrderedDict

        self.registry, self.calendar_id, self.version, self.as_of, self.desk = (
            registry,
            identifier,
            version,
            cutoff,
            desk,
        )
        self.profile, self.sources, self.decisions = profile, sources, decisions
        self.versions, self.date_versions, self._cache = (
            set(),
            {} if record_dates else None,
            OrderedDict(),
        )

    def _view(self, day):
        if day in self._cache:
            result = self._cache.pop(day)
            self._cache[day] = result
            return result
        view = self.registry.get_calendar(
            self.calendar_id,
            version=self.version,
            on_date=day,
            as_of=self.as_of,
            desk=self.desk,
            include_unpublished=not self.profile.historical.require_publication,
        )
        view = replace(view, definition=_bind(view.definition, self.profile, {}))
        for source in _sources(view.definition, day):
            self.decisions.extend(
                check_provenance(source, policies=self.profile, as_of=self.as_of)
            )
            if source not in self.sources:
                self.sources.append(source)
        pin = (view.calendar_id, view.version)
        if pin not in self.versions:
            changed = bool(self.versions)
            self.versions.add(pin)
            if changed:
                self.decisions.append(
                    PolicyDecision(
                        "effective_calendar_version",
                        f"{view.calendar_id}@{view.version} used from candidate {day.isoformat()}.",
                    )
                )
        if self.date_versions is not None:
            self.date_versions[day] = view.version
        self._cache[day] = view
        if len(self._cache) > 4096:
            self._cache.popitem(last=False)
        return view

    def _historical_validate(self, day):
        self._view(day)

    def is_business_day(self, day):
        return self._view(day).is_business_day(day)

    def is_holiday(self, day):
        return self._view(day).is_holiday(day)

    def is_settlement_day(self, day):
        return self._view(day).is_settlement_day(day)

    def session_for_date(self, day):
        view = self._view(day)
        from .historical import bind_calendar

        calendar = bind_calendar(
            view.definition,
            as_of=self.as_of,
            unknown_publication="raise"
            if self.profile.historical.require_publication
            else "include_unpublished",
            allow_projected=self.profile.projection.allow_unconfirmed,
        )
        return calendar.session_for_date(day)

    def is_trading_day(self, day):
        from .sessions import get_session_intervals

        session = self.session_for_date(day)
        return session is not None and bool(
            get_session_intervals(session, permission="execution")
        )


class _ObservedCalendar:
    """Read observer for complete, bounded primitive eligibility traces."""

    def __init__(self, calendar, maximum):
        self.calendar, self.maximum, self.calls = calendar, maximum, []

    def __getattr__(self, name):
        attribute = getattr(self.calendar, name)
        if name not in {
            "is_business_day",
            "is_holiday",
            "is_settlement_day",
            "is_trading_day",
            "session_for_date",
        }:
            return attribute

        def call(*args, **kwargs):
            if len(self.calls) >= self.maximum:
                raise InvalidConfigurationError(
                    "Calculation audit exceeds max_trace_steps; no partial audit is returned."
                )
            value = attribute(*args, **kwargs)
            self.calls.append((name, args, kwargs, value))
            return value

        return call


def _execute(view, operation, day, end, offset, profile, sources):
    from . import business_days as bd

    if operation == "adjust_business_day":
        return bd.adjust_business_day(
            day,
            profile.business_day.adjustment,
            view,
            tie_break=profile.business_day.tie_break,
            max_search_days=profile.business_day.max_search_days,
        )
    if operation == "add_business_days":
        return bd.add_business_days(
            day,
            offset,
            view,
            zero_policy=profile.business_day.zero_offset,
            max_search_days=profile.business_day.max_search_days,
        )
    if operation == "business_days_between":
        return bd.business_days_between(
            day,
            end,
            view,
            include_start=profile.business_day.include_start,
            include_end=profile.business_day.include_end,
        )
    if operation == "add_calendar_months":
        return bd.add_calendar_months(
            day,
            offset,
            view,
            end_of_month=profile.month_end.alignment,
            convention=profile.business_day.adjustment,
            max_search_days=profile.business_day.max_search_days,
        )
    if operation == "session_duration":
        from .sessions import get_session_intervals

        session = view.session_for_date(day)
        if session is None:
            return timedelta()
        sources.append(session.provenance)
        return sum(
            (
                s.to_time_interval().duration
                for s in get_session_intervals(
                    session,
                    permission=profile.session.permission,
                    states=profile.session.states,
                )
            ),
            timedelta(),
        )
    return getattr(view, operation)(day)


def localise_timestamp(value, timezone, *, policies=None):
    from .timezones import localise

    profile = current_policies() if policies is None else policies
    return localise(
        value,
        timezone,
        ambiguous=profile.timezone.ambiguous,
        nonexistent=profile.timezone.nonexistent,
    )


def session_trade_date(calendar, timestamp, *, policies=None, as_of=None):
    """Apply explicit envelope/eligible-segment trade-date mapping to a schedule."""
    from .sessions import get_session_intervals, session_for_timestamp

    profile = current_policies() if policies is None else policies
    session = session_for_timestamp(calendar, timestamp, as_of=as_of)
    if session is None:
        return None
    if profile.session.trade_date_mapping == "segments" and not any(
        interval.contains(timestamp)
        for interval in get_session_intervals(
            session,
            permission=profile.session.permission,
            states=profile.session.states,
        )
    ):
        return None
    return session.trade_date.value


def shift_date(day, days, *, policies=None):
    profile = current_policies() if policies is None else policies
    if type(day) is not date or type(days) is not int:
        raise TypeError("Date shifts require a date and integer days.")
    decisions = ()
    try:
        value = day + timedelta(days=days)
    except OverflowError:
        if profile.date_overflow.action == "raise":
            raise
        value = date.max if days > 0 else date.min
        decisions = (
            PolicyDecision(
                "date_overflow_clamped", "Explicit Gregorian boundary clamp."
            ),
        )
    return CalculationResult(
        value, None, None, None, profile.mode, policy_hash(profile), (), decisions
    )


def recurring_date(year, month, day, *, policies=None):
    profile = current_policies() if policies is None else policies
    _int(year, 1, 9999)
    _int(month, 1, 12)
    # Reject impossible rule definitions even when recurrence skipping is enabled.
    if type(day) is not int or not 1 <= day <= monthrange(2000, month)[1]:
        raise InvalidDateRuleError("Invalid Gregorian recurrence rule.")
    decisions = ()
    try:
        value = date(year, month, day)
    except ValueError:
        action = profile.recurrence.invalid_date
        if action == "raise":
            raise
        value = (
            None if action == "skip" else date(year, month, monthrange(year, month)[1])
        )
        decisions = (
            PolicyDecision(
                "recurrence_" + action,
                "Explicit treatment of a nonexistent occurrence of a valid recurring rule.",
            ),
        )
    return CalculationResult(
        value, None, None, None, profile.mode, policy_hash(profile), (), decisions
    )


def resolve_holidays(records, *, policies=None, weekmask="1111100"):
    from .exceptions import HolidayCollisionError
    from .holidays import resolve_holiday_collisions

    profile = current_policies() if policies is None else policies
    records = tuple(records)
    result = resolve_holiday_collisions(
        records,
        observances={h.holiday_id: profile.holiday.observance for h in records},
        weekmask=weekmask,
        max_search_days=profile.business_day.max_search_days,
    )
    if profile.holiday.collisions == "raise" and len(
        {(h.calendar_id, h.calendar_type, h.jurisdiction, h.date) for h in result}
    ) != len(result):
        raise HolidayCollisionError(
            "Unresolved observed-date collision under holiday policy."
        )
    return result


@dataclass(frozen=True, slots=True)
class OverrideCandidate:
    scope: str
    priority: int
    value: object

    def __post_init__(self):
        _choice(self.scope, {"base", "global", "desk"})
        _int(self.priority, -1_000_000, 1_000_000)


def resolve_override(candidates, *, policies=None):
    profile = current_policies() if policies is None else policies
    candidates = tuple(candidates)
    if not candidates or any(not isinstance(c, OverrideCandidate) for c in candidates):
        raise InvalidConfigurationError("Supply explicit scoped override candidates.")
    rank = lambda c: (profile.override.precedence.index(c.scope), c.priority)
    best = max(candidates, key=rank)
    if any(c.value != best.value for c in candidates if rank(c) == rank(best)):
        raise ConflictingOverrideError(
            "Override scope/priority leaves an unresolved conflict."
        )
    return best.value


@dataclass(frozen=True, slots=True)
class BatchFailure:
    index: int
    error_type: str
    message: str


@dataclass(frozen=True, slots=True)
class BatchPolicyResult:
    values: tuple
    failures: tuple[BatchFailure, ...]
    policy_hash: str


def calculate_batch(calculator, requests, *, policies=None):
    if not isinstance(calculator, CalendarCalculator):
        raise InvalidConfigurationError("Expected CalendarCalculator.")
    profile = (
        (calculator.policies or current_policies()) if policies is None else policies
    )
    calculator = replace(calculator, policies=profile)
    values, failures = [], []
    for index, request in enumerate(requests):
        try:
            if not isinstance(request, Mapping):
                raise TypeError("Batch requests require keyword mappings.")
            values.append(calculator.calculate(**request))
        except (ValueError, TypeError, RuntimeError) as error:
            if profile.batch_error.action == "raise":
                raise
            values.append(None)
            failures.append(BatchFailure(index, type(error).__name__, str(error)))
    return BatchPolicyResult(tuple(values), tuple(failures), policy_hash(profile))


__all__ = [
    "LEGACY",
    "POLICY_CONFIGURATION_KEYS",
    "RESEARCH",
    "STRICT",
    "BatchErrorPolicy",
    "BatchFailure",
    "BatchPolicyResult",
    "BusinessDayPolicy",
    "CachePolicy",
    "CalculationPolicies",
    "CalculationResult",
    "CalendarCalculator",
    "CalendarVerificationPolicy",
    "DateOverflowPolicy",
    "HistoricalPolicy",
    "HolidayPolicy",
    "MissingDataPolicy",
    "MonthEndPolicy",
    "OverrideCandidate",
    "OverridePolicy",
    "PolicyDecision",
    "ProjectionPolicy",
    "RecurrencePolicy",
    "SerialisationPolicy",
    "SessionPolicy",
    "TimezonePolicy",
    "VerificationPolicy",
    "calculate_batch",
    "check_provenance",
    "current_policies",
    "evaluate_verification_policy",
    "localise_timestamp",
    "policies_from_dict",
    "policies_from_json",
    "policies_to_dict",
    "policy_hash",
    "policy_profile",
    "recurring_date",
    "resolve_holidays",
    "resolve_override",
    "session_trade_date",
    "shift_date",
    "using_policies",
    "validate_policy_patch",
    "verification_policy_defaults",
]
