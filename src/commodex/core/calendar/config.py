"""Bounded, data-only calendar configuration and atomic registry loading.

Precedence: defaults < one inherited parent < child. Mappings merge; lists replace
(including empty lists). The last declared exception for a date wins. Schema 0.9
migrates calendar_id/tz/working_week to id/timezone/weekmask; conflicts are errors.
No imports, environment interpolation, includes, Python expressions or YAML aliases
are accepted. Extensions refer only to explicitly registered, pinned capabilities.
"""

from __future__ import annotations

import importlib
import json
import math
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time
from hashlib import sha256
from pathlib import Path
from types import MappingProxyType

from .business_days import BusinessDayCalendar
from .enums import CalendarType, HolidayObservance, OverrideType
from .exceptions import (
    ConfigurationSchemaError,
    HistoricalDataUnavailableError,
    InvalidCalendarError,
)
from .holidays import HolidayCalendar, HolidayRule, is_holiday
from .policies import (
    POLICY_CONFIGURATION_KEYS,
    CalculationPolicies,
    CalendarCalculator,
    policies_from_dict,
    validate_policy_patch,
)
from .registry import CalendarRegistry, canonical_identifier
from .sessions import SessionCalendar, SessionOverride, SessionSchedule, get_session
from .timezones import get_timezone, localise
from .types import (
    CalendarOverride,
    CalendarProvenance,
    HolidayOverride,
    SessionTemplate,
    UTCTimestamp,
    WeekMask,
)

_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_CALENDAR_KEYS = {
    "id",
    "version",
    "name",
    "type",
    "timezone",
    "extends",
    "aliases",
    "weekmask",
    "weekmask_changes",
    "holidays",
    "sessions",
    "schedules",
    "overrides",
    "policies",
    "provenance",
    "valid_from",
    "valid_to",
    "working_days",
    "adapter",
}
_SESSION_KEYS = {
    "name",
    "open",
    "close",
    "open_day_offset",
    "close_day_offset",
    "state",
    "segment",
    "weekmask",
    "settlement",
    "execution_allowed",
    "order_entry_allowed",
    "order_cancel_allowed",
}
_HOLIDAY_KEYS = {
    "id",
    "name",
    "rule",
    "month",
    "day",
    "weekday",
    "occurrence",
    "easter_offset",
    "dates",
    "length",
    "when_weekdays",
    "start_year",
    "end_year",
    "observance",
    "type",
    "jurisdiction",
    "provider",
    "available_years",
    "allow_observed_overlap",
}
_SOURCE_KEYS = {
    "source",
    "source_version",
    "published_at",
    "authority",
    "status",
    "notes",
    "checksum",
    "source_id",
    "source_name",
    "source_url",
    "document_title",
    "document_version",
    "document_section",
    "retrieved_at",
    "effective_from",
    "effective_to",
    "content_hash",
}


def _error(message):
    raise ConfigurationSchemaError(message)


@dataclass(frozen=True, slots=True)
class ConfigurationLimits:
    max_bytes: int = 1_048_576
    max_depth: int = 32
    max_nodes: int = 50_000
    max_calendars: int = 1000
    max_string_length: int = 65_536

    def __post_init__(self):
        for name, cap in (
            ("max_bytes", 67_108_864),
            ("max_depth", 128),
            ("max_nodes", 1_000_000),
            ("max_calendars", 10_000),
            ("max_string_length", 1_048_576),
        ):
            value = getattr(self, name)
            if type(value) is not int or not 1 <= value <= cap:
                _error(f"{name} must be an integer in 1..{cap}.")


def _normalise(value, limits):
    active, count = set(), 0

    def visit(item, depth):
        nonlocal count
        count += 1
        if count > limits.max_nodes or depth > limits.max_depth:
            _error("Configuration node/depth limit exceeded.")
        if isinstance(item, (datetime, date, time)):
            item = item.isoformat()
        if type(item) is str:
            if len(item) > limits.max_string_length:
                _error("Configuration string limit exceeded.")
            return item
        if item is None or type(item) in (bool, int):
            return item
        if type(item) is float:
            if not math.isfinite(item):
                _error("Nonfinite configuration numbers are forbidden.")
            return item
        if id(item) in active:
            _error("Recursive configuration objects are forbidden.")
        active.add(id(item))
        if isinstance(item, Mapping):
            result = {}
            for key, child in item.items():
                if type(key) is not str:
                    _error("Configuration keys must be strings.")
                result[visit(key, depth + 1)] = visit(child, depth + 1)
        elif isinstance(item, (tuple, list)):
            result = [visit(child, depth + 1) for child in item]
        else:
            _error(
                "Configuration permits only data values, not Python objects or callables."
            )
        active.remove(id(item))
        return result

    result = visit(value, 0)
    if len(_json(result).encode("utf-8")) > limits.max_bytes:
        _error("Configuration byte limit exceeded.")
    return result


def _json(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _freeze(value):
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


def _thaw(value):
    if isinstance(value, Mapping):
        return {key: _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    return value


@dataclass(frozen=True, slots=True)
class ConfigurationSnapshot:
    document: Mapping
    migrations: tuple[str, ...] = ()
    limits: ConfigurationLimits = field(default_factory=ConfigurationLimits)
    configuration_hash: str = field(init=False)

    def __post_init__(self):
        data = _normalise(self.document, self.limits)
        object.__setattr__(self, "document", _freeze(data))
        object.__setattr__(self, "migrations", tuple(self.migrations))
        object.__setattr__(
            self, "configuration_hash", sha256(_json(data).encode("utf-8")).hexdigest()
        )


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if type(key) is not str:
            _error("Configuration keys must be strings.")
        if key in result:
            _error(f"Duplicate configuration key: {key!r}.")
        result[key] = value
    return result


def _yaml_module():
    try:
        return importlib.import_module("yaml")
    except ModuleNotFoundError as error:
        raise ConfigurationSchemaError(
            "YAML requires the optional PyYAML/config dependency.", cause=error
        ) from error


def _yaml_load(text, limits):
    yaml = _yaml_module()

    class Loader(yaml.SafeLoader):
        depth = nodes = 0

        def compose_node(self, parent, index):
            if self.check_event(yaml.AliasEvent):
                _error("YAML aliases are forbidden.")
            event = self.peek_event()
            if getattr(event, "anchor", None) is not None:
                _error("YAML anchors are forbidden.")
            self.depth += 1
            self.nodes += 1
            if self.depth > limits.max_depth or self.nodes > limits.max_nodes:
                _error("YAML node/depth limit exceeded.")
            try:
                return super().compose_node(parent, index)
            finally:
                self.depth -= 1

        def construct_mapping(self, node, deep=False):
            return _pairs(
                (
                    self.construct_object(key, deep=True),
                    self.construct_object(value, deep=True),
                )
                for key, value in node.value
            )

    try:
        return yaml.load(text, Loader=Loader)
    except yaml.YAMLError as error:
        raise ConfigurationSchemaError(
            "Invalid or unsafe YAML configuration.", cause=error
        ) from error


def _fields(value, allowed, path, strict):
    if not isinstance(value, Mapping):
        _error(f"{path} must be a mapping.")
    extra = set(value) - allowed
    if strict and extra:
        _error(f"Unknown keys in {path}: {sorted(extra)}.")
    return {key: item for key, item in value.items() if key in allowed}


def _list(value, path):
    if not isinstance(value, (list, tuple)):
        _error(f"{path} must be a list.")
    return value


def _text(value):
    if type(value) is not str or not value.strip():
        _error("Expected a nonempty configuration string.")
    return value


def _mask(value):
    if isinstance(value, Mapping):
        if set(value) != set(_DAYS) or any(
            type(flag) is not bool for flag in value.values()
        ):
            _error("Weekmask must specify all seven weekdays using booleans.")
        return WeekMask(tuple(value[day] for day in _DAYS))
    return WeekMask.from_spec(value)


def _source_schema(value, strict):
    result = _fields(value, _SOURCE_KEYS, "provenance", strict)
    if "notes" in result:
        _list(result["notes"], "provenance.notes")
    _source(result, "1")
    return result


def _session_schema(value, strict):
    result = _fields(value, _SESSION_KEYS, "session", strict)
    for key in (
        "execution_allowed",
        "order_entry_allowed",
        "order_cancel_allowed",
        "settlement",
    ):
        if key in result and type(result[key]) is not bool:
            _error(f"{key} must be bool.")
    if isinstance(result.get("weekmask"), Mapping):
        result["weekmask"] = _fields(
            result["weekmask"], set(_DAYS), "session.weekmask", strict
        )
    _template(result)
    return result


def _calendar_schema(value, strict):
    result = _fields(value, _CALENDAR_KEYS, "calendar", strict)
    if "id" in result:
        result["id"] = canonical_identifier(result["id"])
    for key in ("version", "name", "timezone"):
        if key in result:
            _text(result[key])
    if "timezone" in result:
        get_timezone(result["timezone"])
    if "type" in result:
        CalendarType.from_wire(result["type"])
    if "weekmask" in result:
        if isinstance(result["weekmask"], Mapping):
            result["weekmask"] = _fields(
                result["weekmask"], set(_DAYS), "weekmask", strict
            )
            if any(type(flag) is not bool for flag in result["weekmask"].values()):
                _error("Weekmask flags must be bool.")
        else:
            _mask(result["weekmask"])
    for key in ("aliases", "working_days"):
        if key in result:
            for item in _list(result[key], key):
                _text(item) if key == "aliases" else _date(item)
    for key in ("valid_from", "valid_to"):
        if key in result:
            _date(result[key])
    for key, allowed in (
        ("policies", POLICY_CONFIGURATION_KEYS),
        ("adapter", {"id", "version", "data"}),
    ):
        if key in result:
            result[key] = _fields(result[key], allowed, key, strict)
    if "policies" in result:
        result["policies"] = validate_policy_patch(result["policies"], strict=strict)
    if "provenance" in result:
        result["provenance"] = _source_schema(result["provenance"], strict)
    if isinstance(result.get("extends"), Mapping):
        result["extends"] = _fields(
            result["extends"], {"id", "version"}, "extends", strict
        )
    for key in ("sessions", "holidays", "schedules", "overrides", "weekmask_changes"):
        if key not in result:
            continue
        records = []
        for item in _list(result[key], key):
            if key == "sessions":
                item = _session_schema(item, strict)
            elif key == "holidays":
                item = _fields(item, _HOLIDAY_KEYS, "holiday", strict)
                if "provider" in item:
                    item["provider"] = _fields(
                        item["provider"],
                        {"id", "version", "parameters"},
                        "holiday.provider",
                        strict,
                    )
                _holiday(item, None, validate_only=True)
            elif key == "schedules":
                item = _fields(
                    item,
                    {"from", "to", "version", "published_at", "sessions"},
                    "schedule",
                    strict,
                )
                item["sessions"] = [
                    _session_schema(s, strict)
                    for s in _list(item.get("sessions", []), "schedule.sessions")
                ]
            elif key == "overrides":
                item = _fields(
                    item,
                    {
                        "id",
                        "date",
                        "action",
                        "time",
                        "reason",
                        "published_at",
                        "sessions",
                    },
                    "override",
                    strict,
                )
                if "sessions" in item:
                    item["sessions"] = [
                        _session_schema(s, strict)
                        for s in _list(item["sessions"], "override.sessions")
                    ]
                _exception(item, _source({}, "1"))
            else:
                item = _fields(item, {"from", "weekmask"}, "weekmask_change", strict)
                _date(item.get("from"))
                _mask(item.get("weekmask"))
            records.append(item)
        result[key] = records
    return result


def _checked_schema(value, strict):
    try:
        return _calendar_schema(value, strict)
    except ConfigurationSchemaError:
        raise
    except (ValueError, TypeError) as error:
        raise ConfigurationSchemaError(
            f"Invalid calendar configuration: {error}", cause=error
        ) from error


def _migrate(document):
    version = document.get("schema_version")
    if version == "1.0":
        return document, ()
    if version != "0.9":
        _error(
            "Unsupported configuration schema_version; supported versions are 0.9 and 1.0."
        )

    def rename(record):
        if not isinstance(record, Mapping):
            _error("Legacy calendar must be a mapping.")
        result = dict(record)
        for old, new in (
            ("calendar_id", "id"),
            ("tz", "timezone"),
            ("working_week", "weekmask"),
        ):
            if old in result:
                if new in result:
                    _error(f"Conflicting migration fields: {old} and {new}.")
                result[new] = result.pop(old)
        return result

    migrated = dict(document, schema_version="1.0")
    for key in ("calendar", "defaults"):
        if key in migrated:
            migrated[key] = rename(migrated[key])
    if "calendars" in migrated:
        migrated["calendars"] = [
            rename(record) for record in _list(migrated["calendars"], "calendars")
        ]
    return migrated, ("0.9->1.0",)


def parse_configuration(source, *, format=None, strict=True, limits=None):
    """Parse text/bytes/mappings; file access is a separate explicit operation."""
    limits = ConfigurationLimits() if limits is None else limits
    if type(strict) is not bool or not isinstance(limits, ConfigurationLimits):
        _error("strict must be bool and limits must be ConfigurationLimits.")
    if format is not None and type(format) is not str:
        _error("format must be a string.")
    if isinstance(source, Mapping):
        if format not in (None, "mapping"):
            _error("Mapping input requires mapping format.")
        document = source
    else:
        try:
            if isinstance(source, bytes) and len(source) > limits.max_bytes:
                _error("Configuration byte limit exceeded.")
            text = source.decode("utf-8-sig") if isinstance(source, bytes) else source
            if type(text) is not str or len(text.encode("utf-8")) > limits.max_bytes:
                _error("Configuration requires bounded UTF-8 text or a mapping.")
            text = text.removeprefix("\ufeff")
            selected = "json" if format is None else format.lower()
            if selected == "json":
                document = json.loads(
                    text,
                    object_pairs_hook=_pairs,
                    parse_constant=lambda value: _error("Nonfinite JSON number."),
                )
            elif selected == "toml":
                document = tomllib.loads(text)
            elif selected in {"yaml", "yml"}:
                document = _yaml_load(text, limits)
            else:
                _error("Supported formats: mapping, JSON, TOML and optional YAML.")
        except (
            UnicodeDecodeError,
            json.JSONDecodeError,
            tomllib.TOMLDecodeError,
            RecursionError,
        ) as error:
            raise ConfigurationSchemaError(
                "Invalid configuration text.", cause=error
            ) from error
    document = _normalise(document, limits)
    if not isinstance(document, Mapping):
        _error("Configuration root must be a mapping.")
    document, migrations = _migrate(document)
    root = _fields(
        document,
        {"schema_version", "calendar", "calendars", "defaults"},
        "root",
        strict,
    )
    if ("calendar" in root) == ("calendars" in root):
        _error("Specify exactly one calendar or calendars list.")
    records = (
        [root["calendar"]]
        if "calendar" in root
        else _list(root["calendars"], "calendars")
    )
    if not 1 <= len(records) <= limits.max_calendars:
        _error("Calendar count exceeds the configured limits or is empty.")
    records = [_checked_schema(record, strict) for record in records]
    ids = [_text(record.get("id")) for record in records]
    if len(set(ids)) != len(ids):
        _error("Duplicate calendar identifiers in configuration.")
    result = {
        "schema_version": "1.0",
        "calendar" if "calendar" in root else "calendars": records[0]
        if "calendar" in root
        else records,
    }
    if "defaults" in root:
        result["defaults"] = _checked_schema(root["defaults"], strict)
        if {"id", "extends", "aliases"} & set(result["defaults"]):
            _error("Defaults cannot define identity, aliases or inheritance.")
    return ConfigurationSnapshot(result, migrations, limits)


def validate_configuration(source, **options):
    """Validate the data schema without invoking registered extension code."""
    return parse_configuration(source, **options)


def migrate_configuration(source, **options):
    return parse_configuration(source, **options)


def configuration_hash(configuration):
    return (
        configuration.configuration_hash
        if isinstance(configuration, ConfigurationSnapshot)
        else parse_configuration(configuration).configuration_hash
    )


def _date(value):
    return date.fromisoformat(_text(value))


def _clock(value):
    result = time.fromisoformat(_text(value))
    if result.tzinfo is not None:
        _error("Session clocks must be local wall-clock times without offsets.")
    return result


def _source(data, version):
    label = (
        data.get("source")
        if any(
            data.get(key) is not None for key in ("source", "source_name", "source_url")
        )
        else "User calendar configuration"
    )
    return CalendarProvenance(
        label,
        source_version=data.get(
            "source_version", data.get("document_version", version)
        ),
        authority=data.get("authority"),
        published_at=None
        if data.get("published_at") is None
        else UTCTimestamp(datetime.fromisoformat(data["published_at"])),
        status=data.get("status", "projected"),
        notes=tuple(data.get("notes", ())),
        checksum=data.get("checksum"),
        **{
            key: data[key]
            for key in (
                "source_id",
                "source_name",
                "source_url",
                "document_title",
                "document_version",
                "document_section",
                "content_hash",
            )
            if key in data
        },
        retrieved_at=None
        if data.get("retrieved_at") is None
        else datetime.fromisoformat(data["retrieved_at"]),
        effective_from=None
        if data.get("effective_from") is None
        else _date(data["effective_from"]),
        effective_to=None
        if data.get("effective_to") is None
        else _date(data["effective_to"]),
    )


def _template(data):
    return SessionTemplate(
        _text(data.get("name")),
        _clock(data.get("open")),
        _clock(data.get("close")),
        open_day_offset=data.get("open_day_offset", 0),
        close_day_offset=data.get("close_day_offset", 0),
        state=data.get("state", "trading"),
        segment=data.get("segment", "continuous"),
        applicable_weekdays=_mask(data.get("weekmask", "1111100")),
        is_settlement_window=data.get("settlement", False),
        **{
            key: data[key]
            for key in (
                "execution_allowed",
                "order_entry_allowed",
                "order_cancel_allowed",
            )
            if key in data
        },
    )


@dataclass(frozen=True, slots=True)
class RegisteredHolidayProvider:
    provider_id: str
    version: str
    implementation: object
    parameters: Mapping

    def __call__(self, year):
        return self.implementation(year, **self.parameters)


def _holiday(data, registry, *, validate_only=False):
    kind = data.get("rule", "fixed_date")
    kind = {"fixed_date": "fixed", "custom": "observational"}.get(kind, kind)
    provider = None
    if "provider" in data:
        if registry is None and not validate_only:
            _error("Custom holiday providers require an explicit registry.")
        settings = data["provider"]
        provider_id, provider_version = (
            _text(settings.get("id")),
            _text(settings.get("version")),
        )
        extension = None if validate_only else registry.get_provider(provider_id)
        if extension is not None and (
            extension.version != provider_version
            or "holiday_rules" not in extension.capabilities
        ):
            _error(
                "Holiday provider version/capability does not match the explicit registration."
            )
        implementation = (
            tuple
            if validate_only
            else getattr(extension.implementation, "holiday_dates", None)
            or extension.implementation
        )
        if not callable(implementation):
            _error("Holiday provider requires a holiday_dates callable.")
        parameters = settings.get("parameters", {})
        if not isinstance(parameters, Mapping) or "year" in parameters:
            _error(
                "Holiday provider parameters must be a mapping without reserved year."
            )
        provider = RegisteredHolidayProvider(
            provider_id, provider_version, implementation, _freeze(parameters)
        )
    elif data.get("rule") == "custom":
        _error("Custom holiday rules require a registered provider.")
    return HolidayRule(
        data.get("id", _text(data.get("name"))),
        _text(data.get("name")),
        kind=kind,
        month=data.get("month"),
        day=data.get("day"),
        weekday=data.get("weekday"),
        occurrence=data.get("occurrence", 1),
        easter_offset=data.get("easter_offset"),
        dates=tuple(_date(day) for day in data.get("dates", ())),
        provider=provider,
        provider_version=None if provider is None else provider.version,
        available_years=tuple(data.get("available_years", ())),
        length=data.get("length", 1),
        when_weekdays=tuple(data.get("when_weekdays", range(7))),
        start_year=data.get("start_year", 1583),
        end_year=data.get("end_year", 9999),
        observance=HolidayObservance.from_wire(data.get("observance", "none")),
        holiday_type=data.get("type", "national"),
        jurisdiction=data.get("jurisdiction"),
        allow_observed_overlap=data.get("allow_observed_overlap", False),
    )


def _exception(data, source):
    day, action = (
        _date(data.get("date")),
        OverrideType.from_wire(data.get("action", "closure")),
    )
    clock = None if "time" not in data else _clock(data["time"])
    if (
        action not in {OverrideType.EARLY_CLOSE, OverrideType.LATE_OPEN}
        and clock is not None
    ):
        _error("Exception time applies only to early closes or late opens.")
    holiday = None
    if action in {OverrideType.EARLY_CLOSE, OverrideType.LATE_OPEN}:
        holiday = HolidayOverride(
            day,
            action,
            data.get("reason", "Configured session exception"),
            early_close=clock if action == OverrideType.EARLY_CLOSE else None,
            late_open=clock if action == OverrideType.LATE_OPEN else None,
        )
    sessions = (
        None
        if "sessions" not in data
        else tuple(_template(item) for item in data["sessions"])
    )
    if sessions is not None and action != OverrideType.SESSION_AMENDMENT:
        _error("Exception sessions require session_amendment action.")
    published = (
        source.published_at
        if "published_at" not in data
        else UTCTimestamp(datetime.fromisoformat(data["published_at"]))
    )
    return CalendarOverride(
        day,
        data.get("reason", "Configured exception"),
        override_type=action,
        holiday_override=holiday,
        session_overrides=sessions,
        published_at=published,
        amendment_version=data.get("id"),
    )


@dataclass(frozen=True, slots=True)
class ConfiguredBusinessCalendar:
    base: BusinessDayCalendar
    holidays: HolidayCalendar
    overrides: tuple[CalendarOverride, ...] = ()

    def _override(self, day):
        self.base._check(day)
        return next(
            (o for o in reversed(self.overrides) if o.effective_date == day), None
        )

    def is_holiday(self, day):
        override = self._override(day)
        if override is not None and override.override_type in {
            OverrideType.CLOSURE,
            OverrideType.HOLIDAY_REPLACEMENT,
            OverrideType.REOPENING,
        }:
            return override.override_type != OverrideType.REOPENING
        return day not in self.base.working_days and (
            self.base.is_holiday(day) or is_holiday(self.holidays, day)
        )

    def is_business_day(self, day):
        override = self._override(day)
        if override is not None and override.override_type in {
            OverrideType.CLOSURE,
            OverrideType.HOLIDAY_REPLACEMENT,
            OverrideType.REOPENING,
        }:
            return override.override_type == OverrideType.REOPENING
        return self.base.is_business_day(day) and not self.is_holiday(day)


@dataclass(frozen=True, slots=True)
class ConfiguredCalendar:
    calendar_id: str
    version: str
    name: str
    calendar_type: CalendarType
    timezone: str
    business_calendar: ConfiguredBusinessCalendar
    session_calendar: SessionCalendar
    overrides: tuple[CalendarOverride, ...]
    provenance: CalendarProvenance
    configuration: Mapping
    configuration_hash: str
    valid_from: date
    valid_to: date
    calculation_policies: CalculationPolicies = field(
        default_factory=CalculationPolicies
    )

    def calculate(self, day, *, registry=None, policies=None, **options):
        """Audited production calculation. is_* methods remain raw eligibility primitives."""
        profile = self.calculation_policies if policies is None else policies
        if registry is None:
            registry = CalendarRegistry(**profile.cache.registry_options())
            registry.register_calendar(self)
        options.setdefault("version", self.version)
        return CalendarCalculator(registry, profile).calculate(
            self.calendar_id, day, **options
        )

    def with_calculation_policies(self, policies):
        sessions = replace(
            self.session_calendar,
            ambiguous=policies.timezone.ambiguous,
            nonexistent=policies.timezone.nonexistent,
        )
        return replace(
            self, calculation_policies=policies, session_calendar=sessions
        ).with_registry_overrides(self.overrides)

    def _at(self, as_of):
        if as_of is None:
            return self
        cutoff = as_of if isinstance(as_of, UTCTimestamp) else UTCTimestamp(as_of)
        if (
            self.provenance.published_at is None
            or self.provenance.published_at > cutoff
        ):
            raise HistoricalDataUnavailableError(
                "Configuration publication was not available at the requested instant."
            )
        return self.with_registry_overrides(self.overrides, as_of=cutoff)

    def is_business_day(self, day, *, as_of=None):
        return self._at(as_of).business_calendar.is_business_day(day)

    def is_holiday(self, day, *, as_of=None):
        return self._at(as_of).business_calendar.is_holiday(day)

    def is_settlement_day(self, day, *, as_of=None):
        if self.calendar_type not in {
            CalendarType.SETTLEMENT,
            CalendarType.BANKING,
            CalendarType.CLEARING,
        }:
            raise InvalidCalendarError(
                "Settlement eligibility requires an explicitly typed settlement, banking or clearing calendar."
            )
        return self.is_business_day(day, as_of=as_of)

    def is_trading_day(self, day, *, as_of=None):
        return self._at(as_of).session_calendar.is_trading_day(day, as_of=as_of)

    def session_for_date(self, day, *, as_of=None):
        return get_session(self._at(as_of).session_calendar, day, as_of=as_of)

    def session_intervals(self, start, end, **options):
        return self._at(options.get("as_of")).session_calendar.session_intervals(
            start, end, **options
        )

    def with_registry_overrides(
        self, overrides, *, as_of=None, include_unpublished=False
    ):
        cutoff = (
            None
            if as_of is None
            else (as_of if isinstance(as_of, UTCTimestamp) else UTCTimestamp(as_of))
        )
        visible = tuple(
            o
            for o in overrides
            if cutoff is None
            or o.published_at is not None
            and o.published_at <= cutoff
            or include_unpublished
            and o.published_at is None
        )
        latest = {o.effective_date: o for o in visible}
        business = replace(self.business_calendar, overrides=visible)
        amendments = []
        for day, override in latest.items():
            action, holiday = override.override_type, override.holiday_override

            def instant(clock, day=day):
                return (
                    None
                    if clock is None
                    else localise(
                        datetime.combine(day, clock),
                        self.timezone,
                        ambiguous=self.session_calendar.ambiguous,
                        nonexistent=self.session_calendar.nonexistent,
                    )
                )

            amendments.append(
                SessionOverride(
                    self.calendar_id,
                    day,
                    templates=override.session_overrides,
                    closed=action
                    in {OverrideType.CLOSURE, OverrideType.HOLIDAY_REPLACEMENT},
                    reopen=action == OverrideType.REOPENING,
                    open_at=instant(None if holiday is None else holiday.late_open),
                    close_at=instant(None if holiday is None else holiday.early_close),
                    provenance=replace(
                        self.provenance,
                        published_at=override.published_at,
                        notes=(*self.provenance.notes, override.reason),
                    ),
                )
            )
        schedules = tuple(
            s
            for s in self.session_calendar.schedules
            if cutoff is None
            or s.provenance.published_at is not None
            and s.provenance.published_at <= cutoff
            or include_unpublished
            and s.provenance.published_at is None
        )
        sessions = replace(
            self.session_calendar,
            business_calendar=business,
            overrides=tuple(amendments),
            schedules=schedules,
        )
        return replace(
            self,
            business_calendar=business,
            session_calendar=sessions,
            overrides=visible,
        )


def _merge(parent, child):
    result = _thaw(parent)
    for key, value in child.items():
        result[key] = (
            _merge(result[key], value)
            if isinstance(value, Mapping) and isinstance(result.get(key), Mapping)
            else _thaw(value)
        )
    return result


def _resolve(snapshot, registry):
    document = snapshot.document
    records = (
        (document["calendar"],) if "calendar" in document else document["calendars"]
    )
    by_id, resolved, active, heights = (
        {record["id"]: record for record in records},
        {},
        set(),
        {},
    )

    def visit(identifier, depth=0):
        if identifier in active or depth > snapshot.limits.max_depth:
            _error("Circular or excessively deep calendar inheritance.")
        if identifier in resolved:
            return resolved[identifier]
        active.add(identifier)
        record, parent, height = by_id[identifier], {}, 0
        if "extends" in record:
            reference = record["extends"]
            if isinstance(reference, str):
                parent_id = canonical_identifier(reference)
                if parent_id not in by_id:
                    _error(
                        "Local inheritance parent is missing; external parents require pinned id/version."
                    )
                parent = visit(parent_id, depth + 1)
                height = 1 + heights[parent_id]
            else:
                if registry is None:
                    _error("External inheritance requires an explicit registry.")
                view = registry.get_version(
                    canonical_identifier(reference.get("id")),
                    _text(reference.get("version")),
                )
                parent = getattr(view.definition, "configuration", None)
                if parent is None:
                    _error(
                        "External inheritance requires a calendar created from an exportable configuration."
                    )
            parent = {
                key: value
                for key, value in parent.items()
                if key not in {"id", "aliases", "extends"}
            }
        if height > snapshot.limits.max_depth:
            _error("Calendar inheritance depth exceeds the configured limit.")
        result = _merge(
            _merge(document.get("defaults", {}), parent),
            {k: v for k, v in record.items() if k != "extends"},
        )
        active.remove(identifier)
        resolved[identifier] = result
        heights[identifier] = height
        return result

    return tuple(visit(identifier) for identifier in by_id)


def _build(data, snapshot, registry):
    identifier, version = data["id"], _text(data.get("version", "1"))
    if "adapter" in data:
        if registry is None:
            _error("Calendar adapters require an explicit registry.")
        settings = data["adapter"]
        adapter = registry.get_adapter(_text(settings.get("id")))
        if adapter.version != _text(settings.get("version")):
            _error("Calendar adapter version does not match its pinned registration.")
        return (
            getattr(adapter.implementation, "adapt", None) or adapter.implementation
        )(_freeze(settings.get("data", {})))
    zone = _text(data.get("timezone"))
    get_timezone(zone)
    source = _source(data.get("provenance", {}), version)
    try:
        policies = policies_from_dict(data.get("policies", {}))
    except ValueError as error:
        raise ConfigurationSchemaError(str(error), cause=error) from error
    ambiguous, nonexistent = policies.timezone.ambiguous, policies.timezone.nonexistent
    start, end = (
        _date(data.get("valid_from", "1583-01-01")),
        _date(data.get("valid_to", "9999-12-31")),
    )
    base = BusinessDayCalendar(
        weekmask=_mask(data.get("weekmask", "1111100")),
        working_days=frozenset(_date(day) for day in data.get("working_days", ())),
        valid_from=start,
        valid_to=end,
        weekmask_changes=tuple(
            (_date(change.get("from")), _mask(change.get("weekmask")))
            for change in data.get("weekmask_changes", ())
        ),
    )
    holiday_calendar = HolidayCalendar(
        identifier,
        rules=tuple(_holiday(rule, registry) for rule in data.get("holidays", ())),
        calendar_type=data.get("type", "business"),
        weekmask=base.weekmask,
        provenance=source,
        valid_from=start,
        valid_to=end,
    )
    business = ConfiguredBusinessCalendar(base, holiday_calendar)
    if "sessions" in data and "schedules" in data:
        _error("Specify sessions or effective-dated schedules, not both.")
    schedules = []
    if "schedules" not in data:
        schedules.append(
            SessionSchedule(
                tuple(_template(item) for item in data.get("sessions", ())),
                provenance=source,
            )
        )
    for schedule in data.get("schedules", ()):
        published = (
            source.published_at
            if "published_at" not in schedule
            else UTCTimestamp(datetime.fromisoformat(schedule["published_at"]))
        )
        schedules.append(
            SessionSchedule(
                tuple(_template(item) for item in schedule["sessions"]),
                effective_from=_date(schedule.get("from", "1583-01-01")),
                effective_to=None if "to" not in schedule else _date(schedule["to"]),
                version=_text(schedule.get("version", version)),
                provenance=replace(source, published_at=published),
            )
        )
    sessions = SessionCalendar(
        identifier,
        zone,
        tuple(schedules),
        business_calendar=business,
        valid_from=start,
        valid_to=end,
        ambiguous=ambiguous,
        nonexistent=nonexistent,
    )
    overrides = tuple(_exception(item, source) for item in data.get("overrides", ()))
    ids = [
        item.get("id")
        for item in data.get("overrides", ())
        if item.get("id") is not None
    ]
    if len(set(ids)) != len(ids):
        _error("Duplicate configured override identifiers.")
    result = ConfiguredCalendar(
        identifier,
        version,
        data.get("name", identifier),
        CalendarType.from_wire(data.get("type", "business")),
        zone,
        business,
        sessions,
        overrides,
        source,
        _freeze(data),
        snapshot.configuration_hash,
        start,
        end,
        policies,
    )
    return result.with_registry_overrides(overrides)


def compile_configuration(configuration, *, registry=None):
    snapshot = (
        parse_configuration(_thaw(configuration.document), limits=configuration.limits)
        if isinstance(configuration, ConfigurationSnapshot)
        else parse_configuration(configuration)
    )
    return tuple(
        _build(record, snapshot, registry) for record in _resolve(snapshot, registry)
    )


@dataclass(frozen=True, slots=True)
class ConfigurationLoadResult:
    configuration: ConfigurationSnapshot
    calendars: tuple


def load_configuration(source, *, registry: CalendarRegistry, **options):
    if isinstance(source, ConfigurationSnapshot):
        options.setdefault("limits", source.limits)
        validated = parse_configuration(_thaw(source.document), **options)
        snapshot = replace(
            validated, migrations=(*source.migrations, *validated.migrations)
        )
    else:
        snapshot = parse_configuration(source, **options)
    with registry.transaction():
        records = _resolve(snapshot, registry)
        calendars = tuple(_build(record, snapshot, registry) for record in records)
        for data, calendar in zip(records, calendars):
            registry.register_calendar(
                calendar,
                calendar_id=data["id"],
                version=_text(data.get("version", "1")),
                aliases=data.get("aliases", ()),
            )
    return ConfigurationLoadResult(
        snapshot,
        tuple(
            registry.get_version(data["id"], _text(data.get("version", "1")))
            for data in records
        ),
    )


def load_configuration_file(path, *, registry, format=None, limits=None, **options):
    limits = ConfigurationLimits() if limits is None else limits
    path = Path(path)
    try:
        with path.open("rb") as stream:
            content = stream.read(limits.max_bytes + 1)
    except OSError as error:
        raise ConfigurationSchemaError(
            "Cannot read calendar configuration file.", cause=error
        ) from error
    return load_configuration(
        content,
        registry=registry,
        format=path.suffix.lstrip(".") if format is None else format,
        limits=limits,
        **options,
    )


def _toml(value):
    if value is None:
        _error(
            "TOML export cannot represent null; use JSON or omit optional null fields."
        )
    if isinstance(value, Mapping):
        return (
            "{ "
            + ", ".join(
                f"{json.dumps(key, ensure_ascii=False)} = {_toml(item)}"
                for key, item in value.items()
            )
            + " }"
        )
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml(item) for item in value) + "]"
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def export_configuration(configuration, *, format="json"):
    snapshot = (
        configuration
        if isinstance(configuration, ConfigurationSnapshot)
        else parse_configuration(configuration)
    )
    data = _thaw(snapshot.document)
    if format == "mapping":
        return data
    if format == "json":
        return json.dumps(
            data, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False
        )
    if format == "toml":
        return (
            "\n".join(
                f"{json.dumps(key)} = {_toml(value)}" for key, value in data.items()
            )
            + "\n"
        )
    if format in {"yaml", "yml"}:
        return _yaml_module().safe_dump(data, sort_keys=True, allow_unicode=True)
    _error("Unknown configuration export format.")


__all__ = [
    "ConfigurationLimits",
    "ConfigurationLoadResult",
    "ConfigurationSnapshot",
    "ConfiguredBusinessCalendar",
    "ConfiguredCalendar",
    "RegisteredHolidayProvider",
    "compile_configuration",
    "configuration_hash",
    "export_configuration",
    "load_configuration",
    "load_configuration_file",
    "migrate_configuration",
    "parse_configuration",
    "validate_configuration",
]
