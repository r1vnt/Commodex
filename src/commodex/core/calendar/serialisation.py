"""Versioned, data-only persistence for calendar models and schedule datasets.

Wire names resolve through a fixed package-owned allowlist, never imports/eval or
pickle. Non-data extensions require explicit matching ExtensionBinding instances.
Datetime envelopes retain UTC, local clock, IANA identity, offset and fold. An
installed ruleset that contradicts those facts is rejected rather than guessed.
UTC-only session objects can carry an explicit PersistenceContext; no original
market timezone is inferred from a UTC offset or a calendar identifier.
"""

from __future__ import annotations

import base64
import csv
import importlib
import io
import json
import math
from collections.abc import Mapping
from dataclasses import MISSING, dataclass, fields, is_dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from enum import Enum
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from types import MappingProxyType
from zoneinfo import ZoneInfo

from . import types as ct
from .adapters.exchange_notices import ExchangeNoticeType
from .enums import ALL_CALENDAR_ENUMS
from .exchanges.classifications import (
    ActivityType,
    AuctionEventType,
    CoverageState,
    MarketRelationship,
    MarketSessionState,
    MarketType,
    TimeBasis,
)
from .lifecycle.enums import (
    AmendmentPolicy,
    AnchorType,
    BoundaryPolicy,
    ContractEventType,
    CutoffType,
    EventApplicability,
    EventRelationship,
    EventResolutionStatus,
    InstrumentType,
    LifecycleCompleteness,
    LifecycleState,
    LifecycleWindowType,
    PositionSide,
    SettlementMethod,
    TemporalPrecision,
)
from .periods.enums import PERIOD_ENUMS
from .prompts import enums as prompt_enums
from .rolling.enums import ROLL_ENUMS
from .settlement_calendars import SETTLEMENT_ENUMS

_PROMPT_SERIAL_ENUMS = tuple(
    value
    for value in vars(prompt_enums).values()
    if isinstance(value, type)
    and issubclass(value, prompt_enums.CalendarEnum)
    and value.__module__ == prompt_enums.__name__
)
_SERIAL_ENUMS = (
    ALL_CALENDAR_ENUMS
    + (
        MarketType,
        MarketRelationship,
        CoverageState,
        ActivityType,
        AuctionEventType,
        MarketSessionState,
        TimeBasis,
        ContractEventType,
        EventApplicability,
        EventResolutionStatus,
        InstrumentType,
        SettlementMethod,
        PositionSide,
        TemporalPrecision,
        AnchorType,
        EventRelationship,
        AmendmentPolicy,
        CutoffType,
        BoundaryPolicy,
        LifecycleWindowType,
        LifecycleCompleteness,
        LifecycleState,
        ExchangeNoticeType,
    )
    + ROLL_ENUMS
    + PERIOD_ENUMS
    + SETTLEMENT_ENUMS
    + _PROMPT_SERIAL_ENUMS
)
from .exceptions import (
    BackendUnavailableError,
    InvalidCalendarPayloadError,
    InvalidSchemaVersionError,
    ReferenceDataIntegrityError,
    TimezoneVersionMismatchError,
    UnsupportedSerialisationError,
)

SCHEMA_VERSION = "1.0"


def _enum_wire_name(enum):
    # Qualified prompt names avoid the pre-existing lifecycle AnchorType collision.
    return (
        f"{enum.__module__}.{enum.__qualname__}"
        if enum in _PROMPT_SERIAL_ENUMS
        else enum.__name__
    )


def _text(value):
    if type(value) is not str or not value.strip():
        raise InvalidCalendarPayloadError("Expected a nonempty persistence identifier.")
    return value


def _canonical(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _hash(value):
    return sha256(_canonical(value).encode("utf-8")).hexdigest()


def _utc(value):
    return (
        value.value
        if isinstance(value, ct.UTCTimestamp)
        else ct.UTCTimestamp(value).value
    )


@dataclass(frozen=True, slots=True)
class SerialisationLimits:
    max_bytes: int = 67_108_864
    max_nodes: int = 500_000
    max_depth: int = 64
    max_records: int = 100_000

    def __post_init__(self):
        for name, upper in (
            ("max_bytes", 1_073_741_824),
            ("max_nodes", 5_000_000),
            ("max_depth", 128),
            ("max_records", 1_000_000),
        ):
            value = getattr(self, name)
            if type(value) is not int or not 1 <= value <= upper:
                raise ValueError(f"{name} must lie in 1..{upper}.")


@dataclass(frozen=True, slots=True)
class ExtensionBinding:
    binding_id: str
    version: str
    value: object

    def __post_init__(self):
        _text(self.binding_id)
        _text(self.version)


@dataclass(frozen=True, slots=True)
class PersistenceContext:
    timezone: str | None = None
    timezone_version: str | None = None

    def __post_init__(self):
        if self.timezone is not None:
            from .timezones import get_timezone

            get_timezone(self.timezone)
        if self.timezone_version is not None:
            _text(self.timezone_version)


@dataclass(frozen=True, slots=True)
class CalendarDocument:
    value: object
    context: PersistenceContext
    content_hash: str
    schema_version: str = SCHEMA_VERSION


def _record_types():
    # This list is code-owned. No module path is ever taken from persisted data.
    from . import (
        adjustments,
        business_days,
        composite_calendars,
        config,
        counting,
        date_index,
        date_rules,
        historical,
        holidays,
        intervals,
        ordinals,
        policies,
        recurrence,
        registry,
        sessions,
        trading_days,
        versioning,
        weekmasks,
    )

    modules = (
        ct,
        adjustments,
        business_days,
        composite_calendars,
        config,
        counting,
        date_index,
        date_rules,
        historical,
        holidays,
        intervals,
        ordinals,
        policies,
        recurrence,
        registry,
        sessions,
        trading_days,
        versioning,
        weekmasks,
    )
    from .exchanges import base as market_base
    from .exchanges import gate_closures, session_templates
    from .exchanges import identifiers as market_identifiers
    from .exchanges import registry as market_registry
    from .exchanges import types as market_types

    modules += (
        market_types,
        market_registry,
        market_base,
        market_identifiers,
        gate_closures,
        session_templates,
    )
    from .adapters import exchange_notices
    from .benchmark_calendars import correction_schedules
    from .benchmark_calendars import registry as benchmark_registry
    from .exchanges import delivery_relative_sessions, domain, product_groups
    from .physical_markets import base as physical_markets

    modules += (
        product_groups,
        delivery_relative_sessions,
        domain,
        physical_markets,
        benchmark_registry,
        correction_schedules,
        exchange_notices,
    )
    from .benchmark_calendars import assessment_schedules
    from .benchmark_calendars import providers as benchmark_providers

    modules += (assessment_schedules, benchmark_providers)
    from . import tenors
    from .expiry import product_rules, rule_registry
    from .lifecycle import types as lifecycle_types

    modules += (lifecycle_types, rule_registry, product_rules, tenors)
    from .rolling import deadlines, multi_leg, roll_windows
    from .rolling import overrides as roll_overrides
    from .rolling import registry as roll_registry
    from .rolling import types as roll_types
    from .rolling.strategies import index_based

    modules += (
        roll_types,
        roll_registry,
        roll_windows,
        deadlines,
        multi_leg,
        roll_overrides,
        index_based,
    )
    from .periods import alignment as period_alignment
    from .periods import arithmetic as period_arithmetic
    from .periods import decomposition as period_decomposition
    from .periods import registry as period_registry
    from .periods import types as period_types

    modules += (
        period_types,
        period_registry,
        period_arithmetic,
        period_decomposition,
        period_alignment,
    )
    from . import delivery_periods
    from .periods import fixings as period_fixings
    from .periods import quotational as period_quotational

    modules += (delivery_periods, period_fixings, period_quotational)
    from .physical import common as physical_common
    from .physical import compliance_periods, load_profiles, nominations, windows

    modules += (
        physical_common,
        load_profiles,
        nominations,
        windows,
        compliance_periods,
    )
    from . import reference, reference_adapters, settlement_calendars

    modules += (reference, reference_adapters, settlement_calendars)
    result = {
        f"{cls.__module__}.{cls.__qualname__}": cls
        for module in modules
        for cls in vars(module).values()
        if isinstance(cls, type)
        and not cls.__name__.startswith("_")
        and is_dataclass(cls)
        and cls.__dataclass_params__.frozen
        and cls.__module__ == module.__name__
    }
    result[f"{PersistenceContext.__module__}.{PersistenceContext.__qualname__}"] = (
        PersistenceContext
    )
    # Lazy import avoids an import cycle when the cache uses this codec.
    from . import cache

    result.update(
        {
            f"{cls.__module__}.{cls.__qualname__}": cls
            for cls in vars(cache).values()
            if isinstance(cls, type)
            and not cls.__name__.startswith("_")
            and is_dataclass(cls)
            and cls.__dataclass_params__.frozen
            and cls.__module__ == cache.__name__
        }
    )
    return result


def _bindings(bindings):
    result = {}
    for binding in bindings:
        if not isinstance(binding, ExtensionBinding):
            raise TypeError("Expected ExtensionBinding.")
        key = (binding.binding_id, binding.version)
        if key in result:
            raise ValueError("Duplicate persistence binding.")
        result[key] = binding.value
    return result


class _Encoder:
    def __init__(self, limits, bindings):
        self.limits, self.bindings, self.records = (
            limits,
            _bindings(bindings),
            _record_types(),
        )
        self.nodes, self.active, self.memo = 0, set(), {}

    def encode(self, value, depth=0):
        from .date_rules import Rule, RuleGraph
        from .registry import CalendarRegistry

        self.nodes += 1
        if self.nodes > self.limits.max_nodes or depth > self.limits.max_depth:
            raise InvalidCalendarPayloadError(
                "Calendar persistence node/depth limit exceeded."
            )
        if isinstance(value, Enum):
            if type(value) not in _SERIAL_ENUMS:
                raise UnsupportedSerialisationError("Unknown calendar enumeration.")
            return {
                "type": "enum",
                "name": _enum_wire_name(type(value)),
                "value": value.value,
            }
        if value is None or type(value) in (str, bool, int):
            return value
        if type(value) is float:
            if not math.isfinite(value):
                raise InvalidCalendarPayloadError(
                    "Nonfinite calendar values are forbidden."
                )
            return value
        if type(value) is datetime:
            if value.tzinfo is None or value.utcoffset() is None:
                return {
                    "type": "local_datetime",
                    "value": value.isoformat(),
                    "fold": value.fold,
                }
            if not isinstance(value.tzinfo, (timezone, ZoneInfo)):
                raise UnsupportedSerialisationError(
                    "Convert custom tzinfo objects to an explicit IANA ZoneInfo before persistence."
                )
            offset = value.utcoffset()
            return {
                "type": "datetime",
                "utc": value.astimezone(UTC).isoformat(),
                "local": value.replace(tzinfo=None).isoformat(),
                "zone": getattr(value.tzinfo, "key", None),
                "offset_us": (
                    (offset.days * 86400 + offset.seconds) * 1_000_000
                    + offset.microseconds
                ),
                "fold": value.fold,
                "tz_name": value.tzname(),
            }
        if type(value) is date:
            return {"type": "date", "value": value.isoformat()}
        if type(value) is time:
            if value.tzinfo is not None and not isinstance(
                value.tzinfo, (timezone, ZoneInfo)
            ):
                raise UnsupportedSerialisationError(
                    "Custom time tzinfo requires an explicit adapter."
                )
            return {
                "type": "time",
                "value": value.isoformat(),
                "fold": value.fold,
                "zone": getattr(value.tzinfo, "key", None),
            }
        if isinstance(value, timedelta):
            return {
                "type": "timedelta",
                "days": value.days,
                "seconds": value.seconds,
                "microseconds": value.microseconds,
            }
        if isinstance(value, (Decimal, Fraction, ZoneInfo, bytes)):
            if isinstance(value, Decimal) and not value.is_finite():
                raise InvalidCalendarPayloadError("Nonfinite decimal value.")
            return {
                "type": type(value).__name__,
                "value": value.hex() if isinstance(value, bytes) else str(value),
            }
        for (name, version), bound in self.bindings.items():
            if bound is value or callable(bound) and callable(value) and bound == value:
                return {"type": "binding", "id": name, "version": version}
        identity = id(value)
        if identity in self.active:
            raise InvalidCalendarPayloadError("Recursive calendar persistence payload.")
        self.active.add(identity)
        try:
            encode = lambda item: self.encode(item, depth + 1)
            if isinstance(value, Rule):
                return {"type": "date_rule", "value": encode(value.to_dict())}
            if isinstance(value, RuleGraph):
                return {"type": "rule_graph", "value": encode(value.to_dict())}
            if isinstance(value, CalendarRegistry):
                snapshot = value.snapshot()
                state = snapshot._state
                return {
                    "type": "registry",
                    "entries": encode(tuple(state.entries.values())),
                    "aliases": encode(state.aliases),
                    "providers": encode(tuple(state.providers.values())),
                    "adapters": encode(tuple(state.adapters.values())),
                    "overrides": encode(tuple(state.overrides.values())),
                    "serial": state.serial,
                    "cache_max_entries": snapshot._cache_max_entries,
                    "registry_hash": snapshot.registry_hash(),
                }
            if isinstance(value, Mapping):
                if any(type(key) is not str for key in value):
                    raise UnsupportedSerialisationError(
                        "Calendar data mappings require string keys."
                    )
                return {
                    "type": "mapping",
                    "items": {key: encode(item) for key, item in sorted(value.items())},
                }
            if isinstance(value, (tuple, list, set, frozenset)):
                # Assign shared-record IDs in a deterministic order, including
                # when a process randomises set iteration order.
                ordered = (
                    sorted(
                        value,
                        key=lambda item: _canonical(
                            _Encoder(
                                self.limits,
                                tuple(
                                    ExtensionBinding(name, revision, bound)
                                    for (name, revision), bound in self.bindings.items()
                                ),
                            ).encode(item)
                        ),
                    )
                    if isinstance(value, (set, frozenset))
                    else value
                )
                items = [encode(item) for item in ordered]
                return {
                    "type": "frozenset"
                    if isinstance(value, (set, frozenset))
                    else "tuple",
                    "items": sorted(items, key=_canonical)
                    if isinstance(value, (set, frozenset))
                    else items,
                }
            name = f"{type(value).__module__}.{type(value).__qualname__}"
            if self.records.get(name) is type(value):
                if identity in self.memo:
                    return {"type": "reference", "id": self.memo[identity]}
                reference = "record-" + str(len(self.memo))
                self.memo[identity] = reference
                # Date-keyed ordinal maps are derived from eligible_dates. Keep
                # them out of interchange mappings (which require string keys).
                derived = (
                    {"ordinal_positions"}
                    if name == "commodex.core.calendar.date_index.BusinessDayIndex"
                    else set()
                )
                return {
                    "type": "shared_record",
                    "id": reference,
                    "value": {
                        "type": "record",
                        "name": name,
                        "fields": {
                            f.name: encode(getattr(value, f.name))
                            for f in fields(value)
                            if f.init and f.name not in derived
                        },
                    },
                }
            raise UnsupportedSerialisationError(
                "Unsupported calendar object; custom implementations require explicit versioned bindings/adapters."
            )
        finally:
            self.active.remove(identity)


_SHAPES = {
    "enum": {"type", "name", "value"},
    "binding": {"type", "id", "version"},
    "local_datetime": {"type", "value", "fold"},
    "datetime": {"type", "utc", "local", "zone", "offset_us", "fold", "tz_name"},
    "date": {"type", "value"},
    "time": {"type", "value", "fold", "zone"},
    "timedelta": {"type", "days", "seconds", "microseconds"},
    "Decimal": {"type", "value"},
    "Fraction": {"type", "value"},
    "ZoneInfo": {"type", "value"},
    "bytes": {"type", "value"},
    "mapping": {"type", "items"},
    "tuple": {"type", "items"},
    "frozenset": {"type", "items"},
    "date_rule": {"type", "value"},
    "rule_graph": {"type", "value"},
    "record": {"type", "name", "fields"},
    "registry": {
        "type",
        "entries",
        "aliases",
        "providers",
        "adapters",
        "overrides",
        "serial",
        "cache_max_entries",
        "registry_hash",
    },
    "shared_record": {"type", "id", "value"},
    "reference": {"type", "id"},
}


def _preflight(values, limits):
    """Index DAG references and bound expanded size before constructors can hash it."""
    definitions, nodes = {}, 0

    def children(value):
        # A user's mapping may itself contain keys named type/id/value. Its
        # container is data, never an additional typed envelope.
        if value.get("type") == "mapping" and isinstance(value.get("items"), Mapping):
            return value["items"].values()
        if value.get("type") == "record" and isinstance(value.get("fields"), Mapping):
            return value["fields"].values()
        return value.values()

    def scan(value, depth=0):
        nonlocal nodes
        nodes += 1
        if nodes > limits.max_nodes * 8 or depth > limits.max_depth * 4 + 16:
            raise InvalidCalendarPayloadError(
                "Persistence envelope exceeds structural limits."
            )
        if isinstance(value, Mapping):
            if value.get("type") == "shared_record":
                identifier = _text(value.get("id"))
                if identifier in definitions or len(identifier) > 128:
                    raise InvalidCalendarPayloadError(
                        "Duplicate/invalid shared record identifier."
                    )
                definitions[identifier] = value.get("value")
            for child in children(value):
                scan(child, depth + 1)
        elif isinstance(value, list):
            for child in value:
                scan(child, depth + 1)

    scan(values)
    costs, active = {}, set()

    def cost(value):
        if isinstance(value, Mapping):
            if value.get("type") in {"reference", "shared_record"}:
                identifier = value.get("id")
                if (
                    type(identifier) is not str
                    or identifier not in definitions
                    or identifier in active
                ):
                    raise InvalidCalendarPayloadError(
                        "Unknown or recursive shared calendar reference."
                    )
                if identifier not in costs:
                    active.add(identifier)
                    costs[identifier] = cost(definitions[identifier])
                    active.remove(identifier)
                total = 1 + costs[identifier]
            else:
                total = 1 + sum(cost(child) for child in children(value))
        elif isinstance(value, list):
            total = 1 + sum(cost(child) for child in value)
        else:
            total = 1
        if total > limits.max_nodes:
            raise InvalidCalendarPayloadError(
                "Expanded calendar reference graph exceeds the node limit."
            )
        return total

    cost(values)
    return definitions


class _Decoder:
    def __init__(self, limits, bindings, definitions=None):
        self.limits, self.bindings, self.records, self.nodes = (
            limits,
            _bindings(bindings),
            _record_types(),
            0,
        )
        self.definitions, self.references, self.active = (
            {} if definitions is None else definitions,
            {},
            set(),
        )

    def decode(self, value, depth=0):
        self.nodes += 1
        if depth > self.limits.max_depth or self.nodes > self.limits.max_nodes:
            raise InvalidCalendarPayloadError(
                "Calendar persistence node/depth limit exceeded."
            )
        if value is None or type(value) in (str, bool, int):
            return value
        if type(value) is float and math.isfinite(value):
            return value
        if not isinstance(value, Mapping) or type(value.get("type")) is not str:
            raise InvalidCalendarPayloadError(
                "Expected a typed calendar data envelope."
            )
        kind = value["type"]
        if kind not in _SHAPES or set(value) != _SHAPES[kind]:
            raise InvalidCalendarPayloadError(
                "Unknown or malformed calendar data envelope."
            )
        decode = lambda item: self.decode(item, depth + 1)
        if kind in {"reference", "shared_record"}:
            identifier = value["id"]
            if identifier in self.active or identifier not in self.definitions:
                raise InvalidCalendarPayloadError(
                    "Unknown or recursive calendar reference."
                )
            if identifier not in self.references:
                self.active.add(identifier)
                result = decode(self.definitions[identifier])
                if not is_dataclass(result) or not result.__dataclass_params__.frozen:
                    raise InvalidCalendarPayloadError(
                        "Shared references require immutable calendar records."
                    )
                self.references[identifier] = result
                self.active.remove(identifier)
            return self.references[identifier]
        if kind == "binding":
            key = (_text(value["id"]), _text(value["version"]))
            if key not in self.bindings:
                raise UnsupportedSerialisationError(
                    "Explicit matching extension binding is required; no dynamic import is permitted."
                )
            return self.bindings[key]
        if kind == "enum":
            enum = next(
                (cls for cls in _SERIAL_ENUMS if _enum_wire_name(cls) == value["name"]),
                None,
            )
            if enum is None:
                raise InvalidCalendarPayloadError("Unknown calendar enumeration.")
            return enum.from_wire(value["value"])
        if kind == "datetime":
            utc, local = (
                datetime.fromisoformat(value["utc"]),
                datetime.fromisoformat(value["local"]),
            )
            if (
                utc.tzinfo is None
                or utc.utcoffset() != timedelta()
                or local.tzinfo is not None
            ):
                raise InvalidCalendarPayloadError(
                    "UTC/local timestamp envelopes disagree."
                )
            if (
                type(value["fold"]) is not int
                or value["fold"] not in (0, 1)
                or type(value["offset_us"]) is not int
            ):
                raise InvalidCalendarPayloadError("Invalid fold/offset metadata.")
            zone = (
                ZoneInfo(value["zone"])
                if value["zone"] is not None
                else timezone(
                    timedelta(microseconds=value["offset_us"]),
                    value["tz_name"] or "fixed-offset",
                )
            )
            result = utc.astimezone(zone).replace(
                fold=value["fold"]
                if value["zone"] is None
                else utc.astimezone(zone).fold
            )
            offset = result.utcoffset()
            offset_us = (
                offset.days * 86400 + offset.seconds
            ) * 1_000_000 + offset.microseconds
            if (
                result.replace(tzinfo=None) != local
                or result.fold != value["fold"]
                or offset_us != value["offset_us"]
                or value["zone"] is not None
                and result.tzname() != value["tz_name"]
            ):
                raise TimezoneVersionMismatchError(
                    "Installed timezone rules contradict persisted UTC/local/fold metadata."
                )
            return result
        if kind == "local_datetime":
            result = datetime.fromisoformat(value["value"])
            if (
                result.tzinfo is not None
                or type(value["fold"]) is not int
                or value["fold"] not in (0, 1)
            ):
                raise InvalidCalendarPayloadError("Invalid local-clock timestamp.")
            return result.replace(fold=value["fold"])
        if kind == "date":
            return date.fromisoformat(value["value"])
        if kind == "time":
            result = time.fromisoformat(value["value"])
            if type(value["fold"]) is not int or value["fold"] not in (0, 1):
                raise InvalidCalendarPayloadError("Invalid persisted time fold.")
            if value["zone"] is not None:
                if result.tzinfo is not None:
                    raise InvalidCalendarPayloadError(
                        "A time without a date cannot assert both IANA rules and a fixed offset."
                    )
                result = result.replace(tzinfo=ZoneInfo(value["zone"]))
            return result.replace(fold=value["fold"])
        if kind == "timedelta":
            return timedelta(
                days=value["days"],
                seconds=value["seconds"],
                microseconds=value["microseconds"],
            )
        if kind in {"Decimal", "Fraction", "ZoneInfo", "bytes"}:
            result = {
                "Decimal": Decimal,
                "Fraction": Fraction,
                "ZoneInfo": ZoneInfo,
                "bytes": bytes.fromhex,
            }[kind](value["value"])
            if isinstance(result, Decimal) and not result.is_finite():
                raise InvalidCalendarPayloadError("Nonfinite decimal value.")
            return result
        if kind == "mapping":
            if not isinstance(value["items"], Mapping) or any(
                type(key) is not str for key in value["items"]
            ):
                raise InvalidCalendarPayloadError("Invalid calendar mapping.")
            return MappingProxyType(
                {key: decode(item) for key, item in value["items"].items()}
            )
        if kind in {"tuple", "frozenset"}:
            if not isinstance(value["items"], list):
                raise InvalidCalendarPayloadError("Invalid calendar sequence.")
            items = tuple(decode(item) for item in value["items"])
            return frozenset(items) if kind == "frozenset" else items
        if kind in {"date_rule", "rule_graph"}:
            from .date_rules import graph_from_dict, rule_from_dict

            payload = _plain(decode(value["value"]))
            return (rule_from_dict if kind == "date_rule" else graph_from_dict)(
                payload, max_depth=self.limits.max_depth
            )
        if kind == "record":
            cls = self.records.get(value["name"])
            if cls is None or not isinstance(value["fields"], Mapping):
                raise InvalidCalendarPayloadError(
                    "Unknown calendar record; arbitrary object loading is forbidden."
                )
            allowed = {f.name for f in fields(cls) if f.init}
            from .date_index import BusinessDayIndex

            if cls is BusinessDayIndex:
                allowed.discard("ordinal_positions")
            if set(value["fields"]) - allowed:
                raise InvalidCalendarPayloadError("Unknown calendar record fields.")
            arguments = {key: decode(item) for key, item in value["fields"].items()}
            if cls is BusinessDayIndex:
                arguments["ordinal_positions"] = {
                    day: position
                    for position, day in enumerate(arguments.get("eligible_dates", ()))
                }
            result = cls(**arguments)
            if isinstance(result, ct.CalendarResult):
                from .provenance import verify_result_integrity

                verify_result_integrity(result)
            return result
        if kind == "registry":
            from .registry import (
                CalendarRegistration,
                CalendarRegistry,
                ExtensionRegistration,
                OverrideRegistration,
                _State,
                _validate,
            )

            entries, providers, adapters, overrides = (
                decode(value[name])
                for name in ("entries", "providers", "adapters", "overrides")
            )
            aliases = decode(value["aliases"])
            if (
                not isinstance(aliases, Mapping)
                or any(
                    type(k) is not str or type(v) is not str for k, v in aliases.items()
                )
                or any(
                    not isinstance(collection, tuple)
                    or any(not isinstance(item, cls) for item in collection)
                    for collection, cls in (
                        (entries, CalendarRegistration),
                        (providers, ExtensionRegistration),
                        (adapters, ExtensionRegistration),
                        (overrides, OverrideRegistration),
                    )
                )
            ):
                raise InvalidCalendarPayloadError(
                    "Invalid registry snapshot record types."
                )
            if (
                len({(e.calendar_id, e.version) for e in entries}) != len(entries)
                or len({e.extension_id for e in providers}) != len(providers)
                or len({e.extension_id for e in adapters}) != len(adapters)
                or len(
                    {
                        (e.calendar_id, e.version, e.desk, e.override_id)
                        for e in overrides
                    }
                )
                != len(overrides)
            ):
                raise InvalidCalendarPayloadError(
                    "Duplicate registry snapshot records."
                )
            if type(value["serial"]) is not int or value["serial"] < max(
                (e.ordinal for e in (*entries, *overrides)), default=0
            ):
                raise InvalidCalendarPayloadError("Invalid registry snapshot order.")
            state = _State(
                MappingProxyType({(e.calendar_id, e.version): e for e in entries}),
                aliases,
                MappingProxyType({e.extension_id: e for e in providers}),
                MappingProxyType({e.extension_id: e for e in adapters}),
                MappingProxyType(
                    {
                        (e.calendar_id, e.version, e.desk or "", e.override_id): e
                        for e in overrides
                    }
                ),
                value["serial"],
                True,
            )
            _validate(state)
            registry = CalendarRegistry(cache_max_entries=value["cache_max_entries"])
            registry._state = state
            registry.verify_integrity(value["registry_hash"])
            return registry
        raise InvalidCalendarPayloadError("Unsupported calendar payload.")


def _plain(value):
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    return value


def to_dict(value, *, context=None, bindings=(), limits=None):
    limits = SerialisationLimits() if limits is None else limits
    if not isinstance(limits, SerialisationLimits):
        raise TypeError("Expected SerialisationLimits.")
    context = PersistenceContext() if context is None else context
    if not isinstance(context, PersistenceContext):
        raise TypeError("Expected PersistenceContext.")
    encoder = _Encoder(limits, bindings)
    body = {
        "schema_version": SCHEMA_VERSION,
        "context": encoder.encode(context),
        "value": encoder.encode(value),
    }
    result = {**body, "content_hash": _hash(body)}
    if len(_canonical(result).encode("utf-8")) > limits.max_bytes:
        raise InvalidCalendarPayloadError("Calendar persistence byte limit exceeded.")
    return result


def from_dict(
    document,
    *,
    bindings=(),
    limits=None,
    return_document=False,
    validate_timezone_version=True,
):
    limits = SerialisationLimits() if limits is None else limits
    if not isinstance(limits, SerialisationLimits):
        raise TypeError("Expected SerialisationLimits.")
    if (
        not isinstance(document, Mapping)
        or document.get("schema_version") != SCHEMA_VERSION
    ):
        raise InvalidSchemaVersionError("Unsupported calendar persistence schema.")
    if set(document) != {"schema_version", "context", "value", "content_hash"}:
        raise InvalidCalendarPayloadError("Unknown calendar document fields.")
    try:
        if len(_canonical(document).encode("utf-8")) > limits.max_bytes:
            raise InvalidCalendarPayloadError(
                "Calendar persistence byte limit exceeded."
            )
        body = {key: document[key] for key in ("schema_version", "context", "value")}
        if _hash(body) != document["content_hash"]:
            raise ReferenceDataIntegrityError(
                "Calendar document content hash mismatch."
            )
        definitions = _preflight([document["context"], document["value"]], limits)
        decoder = _Decoder(limits, bindings, definitions)
        context = decoder.decode(document["context"])
        if not isinstance(context, PersistenceContext):
            raise InvalidCalendarPayloadError("Invalid calendar persistence context.")
        if validate_timezone_version and context.timezone_version is not None:
            from .timezones import timezone_data_version

            installed = timezone_data_version()
            if installed != context.timezone_version:
                raise TimezoneVersionMismatchError(
                    "Persisted timezone database version differs from the installed ruleset."
                )
        value = decoder.decode(document["value"])
        return (
            CalendarDocument(value, context, document["content_hash"])
            if return_document
            else value
        )
    except (
        KeyError,
        TypeError,
        ValueError,
        ArithmeticError,
        AttributeError,
        RecursionError,
    ) as error:
        if isinstance(
            error,
            (
                InvalidCalendarPayloadError,
                ReferenceDataIntegrityError,
                TimezoneVersionMismatchError,
                UnsupportedSerialisationError,
            ),
        ):
            raise
        raise InvalidCalendarPayloadError(
            "Malformed calendar persistence payload.", cause=error
        ) from error


def dumps(value, **options):
    return _canonical(to_dict(value, **options))


def loads(text, *, limits=None, **options):
    limits = SerialisationLimits() if limits is None else limits
    if not isinstance(limits, SerialisationLimits):
        raise TypeError("Expected SerialisationLimits.")
    if isinstance(text, bytes):
        if len(text) > limits.max_bytes:
            raise InvalidCalendarPayloadError(
                "Calendar persistence byte limit exceeded."
            )
        try:
            text = text.decode("utf-8")
        except UnicodeDecodeError as error:
            raise InvalidCalendarPayloadError(
                "Calendar JSON must be UTF-8.", cause=error
            ) from error
    if type(text) is not str or len(text.encode("utf-8")) > limits.max_bytes:
        raise InvalidCalendarPayloadError("Calendar JSON must be bounded text.")

    def pairs(items):
        result = {}
        for key, item in items:
            if key in result:
                raise InvalidCalendarPayloadError("Duplicate calendar JSON key.")
            result[key] = item
        return result

    try:
        document = json.loads(
            text,
            object_pairs_hook=pairs,
            parse_constant=lambda value: (_ for _ in ()).throw(
                InvalidCalendarPayloadError("Nonfinite calendar JSON number.")
            ),
        )
    except (ValueError, RecursionError) as error:
        if isinstance(error, InvalidCalendarPayloadError):
            raise
        raise InvalidCalendarPayloadError(
            "Malformed calendar JSON.", cause=error
        ) from error
    return from_dict(document, limits=limits, **options)


def immutable_copy(value, *, bindings=(), limits=None):
    """Construct an owned immutable data snapshot through the safe codec."""
    return from_dict(
        to_dict(value, bindings=bindings, limits=limits),
        bindings=bindings,
        limits=limits,
    )


def json_schema():
    """Structural JSON Schema; from_dict also checks hashes and model invariants."""
    ref = {"$ref": "#/$defs/value"}
    string = {"type": "string"}
    nullable = {"type": ["string", "null"]}
    integer = {"type": "integer"}
    shapes = []

    def record_shape(tag, properties):
        return {
            "type": "object",
            "required": sorted(properties),
            "additionalProperties": False,
            "properties": {**properties, "type": {"const": tag}},
        }

    for tag, names in sorted(_SHAPES.items()):
        if tag in {"record", "enum"}:
            continue
        properties = {name: string for name in names}
        if tag in {"date_rule", "rule_graph", "shared_record"}:
            properties["value"] = ref
        if tag in {"tuple", "frozenset"}:
            properties["items"] = {"type": "array", "items": ref}
        if tag == "mapping":
            properties["items"] = {"type": "object", "additionalProperties": ref}
        for name in names & {
            "fold",
            "offset_us",
            "days",
            "seconds",
            "microseconds",
            "serial",
            "cache_max_entries",
        }:
            properties[name] = integer
        if "fold" in names:
            properties["fold"] = {"enum": [0, 1]}
        for name in names & {"zone", "tz_name"}:
            properties[name] = nullable
        if tag == "registry":
            for name in ("entries", "aliases", "providers", "adapters", "overrides"):
                properties[name] = ref
        shapes.append(record_shape(tag, properties))
    for name, cls in sorted(_record_types().items()):
        members = [f for f in fields(cls) if f.init]
        shapes.append(
            record_shape(
                "record",
                {
                    "type": {},
                    "name": {"const": name},
                    "fields": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {f.name: ref for f in members},
                        "required": [
                            f.name
                            for f in members
                            if f.default is MISSING and f.default_factory is MISSING
                        ],
                    },
                },
            )
        )
    for enum in _SERIAL_ENUMS:
        shapes.append(
            record_shape(
                "enum",
                {
                    "type": {},
                    "name": {"const": _enum_wire_name(enum)},
                    "value": {"enum": [member.value for member in enum]},
                },
            )
        )
    # Dispatch on discriminators before visiting recursive fields. A flat anyOf
    # retries nested payloads for every record class and grows exponentially.
    tagged = {}
    records, enums = {}, {}
    for shape in shapes:
        tag = shape["properties"]["type"]["const"]
        if tag in {"record", "enum"}:
            (records if tag == "record" else enums)[
                shape["properties"]["name"]["const"]
            ] = shape
        else:
            tagged[tag] = shape

    def dispatch(key, choices):
        return {
            "properties": {key: {"enum": sorted(choices)}},
            "required": [key],
            "allOf": [
                {"if": {"properties": {key: {"const": name}}}, "then": shape}
                for name, shape in choices.items()
            ],
        }

    tagged["record"] = dispatch("name", records)
    tagged["enum"] = dispatch("name", enums)
    value_schema = {
        "if": {"type": "object"},
        "then": dispatch("type", tagged),
        "else": {"type": ["null", "boolean", "integer", "number", "string"]},
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Commodex calendar document",
        "type": "object",
        "required": ["schema_version", "context", "value", "content_hash"],
        "additionalProperties": False,
        "properties": {
            "schema_version": {"const": SCHEMA_VERSION},
            "content_hash": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            "context": ref,
            "value": ref,
        },
        "$defs": {"value": value_schema},
    }


_COLUMNS = (
    "calendar_id",
    "calendar_version",
    "trade_date",
    "record_kind",
    "start_utc",
    "end_utc",
    "timezone",
    "timezone_version",
    "payload_json",
)


def _index(value, context):
    assigned = getattr(value, "trade_date", None)
    assigned = assigned.value if isinstance(assigned, ct.TradeDate) else assigned
    start, end = (
        getattr(value, "open_time", getattr(value, "start", None)),
        getattr(value, "close_time", getattr(value, "end", None)),
    )
    start = (
        _utc(start).isoformat()
        if isinstance(start, (datetime, ct.UTCTimestamp))
        else ""
    )
    end = _utc(end).isoformat() if isinstance(end, (datetime, ct.UTCTimestamp)) else ""
    return {
        "calendar_id": str(
            getattr(value, "calendar_id", getattr(value, "exchange_id", "")) or ""
        ),
        "calendar_version": str(
            getattr(value, "calendar_version", getattr(value, "version", "")) or ""
        ),
        "trade_date": assigned.isoformat() if type(assigned) is date else "",
        "record_kind": type(value).__name__,
        "start_utc": start,
        "end_utc": end,
        "timezone": context.timezone or "",
        "timezone_version": context.timezone_version or "",
    }


def schedule_rows(values, *, context=None, bindings=(), limits=None):
    limits = SerialisationLimits() if limits is None else limits
    context = PersistenceContext() if context is None else context
    result = []
    for value in values:
        if len(result) >= limits.max_records:
            raise InvalidCalendarPayloadError("Schedule record limit exceeded.")
        result.append(
            {
                **_index(value, context),
                "payload_json": dumps(
                    value, context=context, bindings=bindings, limits=limits
                ),
            }
        )
    if len(_canonical(result).encode("utf-8")) > limits.max_bytes:
        raise InvalidCalendarPayloadError("Schedule dataset byte limit exceeded.")
    return tuple(result)


def _read_rows(
    rows,
    *,
    bindings=(),
    limits=None,
    return_documents=False,
    validate_timezone_version=True,
):
    limits = SerialisationLimits() if limits is None else limits
    result, size = [], 0
    for row in rows:
        if len(result) >= limits.max_records or set(row) != set(_COLUMNS):
            raise InvalidCalendarPayloadError("Invalid schedule dataset shape/count.")
        if any(type(value) is not str for value in row.values()):
            raise InvalidCalendarPayloadError(
                "Schedule cells must contain text, without nulls."
            )
        size += sum(len(value.encode("utf-8")) for value in row.values())
        if size > limits.max_bytes:
            raise InvalidCalendarPayloadError("Schedule dataset byte limit exceeded.")
        document = loads(
            row["payload_json"],
            bindings=bindings,
            limits=limits,
            return_document=True,
            validate_timezone_version=validate_timezone_version,
        )
        if any(
            row[key] != value
            for key, value in _index(document.value, document.context).items()
        ):
            raise ReferenceDataIntegrityError(
                "Flat schedule indexes disagree with their typed payload."
            )
        result.append(document if return_documents else document.value)
    return tuple(result)


def to_csv(values, **options):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(schedule_rows(values, **options))
    return stream.getvalue()


def from_csv(text, **options):
    limits = options.get("limits") or SerialisationLimits()
    if type(text) is not str or len(text.encode("utf-8")) > limits.max_bytes:
        raise InvalidCalendarPayloadError("CSV input must be bounded text.")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    if reader.fieldnames != list(_COLUMNS):
        raise InvalidCalendarPayloadError(
            "CSV requires the versioned flat schedule columns; official files use explicit adapters."
        )
    return _read_rows(reader, **options)


def _arrow():
    try:
        return importlib.import_module("pyarrow")
    except ModuleNotFoundError as error:
        raise BackendUnavailableError(
            "Arrow/Parquet require the optional pyarrow data dependency.", cause=error
        ) from error


def to_arrow(values, **options):
    pa = _arrow()
    schema = pa.schema(
        [(name, pa.string()) for name in _COLUMNS],
        metadata={b"commodex.calendar.schema": SCHEMA_VERSION.encode()},
    )
    return pa.Table.from_pylist(list(schedule_rows(values, **options)), schema=schema)


def from_arrow(table, **options):
    pa = _arrow()
    limits = options.get("limits") or SerialisationLimits()
    if not isinstance(table, pa.Table) or tuple(table.column_names) != _COLUMNS:
        raise InvalidCalendarPayloadError("Unknown Arrow calendar schedule schema.")
    if (table.schema.metadata or {}).get(
        b"commodex.calendar.schema"
    ) != SCHEMA_VERSION.encode():
        raise InvalidSchemaVersionError("Unknown Arrow calendar schema version.")
    if table.num_rows > limits.max_records or table.nbytes > limits.max_bytes:
        raise InvalidCalendarPayloadError("Arrow schedule exceeds resource limits.")
    return _read_rows(table.to_pylist(), **options)


def to_parquet(values, path, **options):
    table = to_arrow(values, **options)
    parquet = importlib.import_module("pyarrow.parquet")
    parquet.write_table(table, Path(path), compression="zstd")


def from_parquet(path, **options):
    _arrow()
    parquet = importlib.import_module("pyarrow.parquet")
    limits = options.get("limits") or SerialisationLimits()
    file = parquet.ParquetFile(Path(path))
    estimated = sum(
        file.metadata.row_group(i).column(j).total_uncompressed_size
        for i in range(file.metadata.num_row_groups)
        for j in range(file.metadata.num_columns)
    )
    if file.metadata.num_rows > limits.max_records or estimated > limits.max_bytes:
        raise InvalidCalendarPayloadError(
            "Parquet schedule exceeds decompressed resource limits."
        )
    return from_arrow(file.read(), **options)


def export_configuration(value, *, format="toml"):
    from .config import export_configuration as export

    return export(value, format=format)


def import_configuration(value, *, format="toml", **options):
    from .config import parse_configuration

    return parse_configuration(value, format=format, **options)


def to_icalendar(values, *, published_at, **options):
    """Bounded UTC VEVENT interchange with a lossless typed calendar attachment.

    This deliberately exports concrete intervals, not recurrence rules or a
    VTIMEZONE definition. Supply publication time explicitly for reproducibility.
    UTC boundaries support ordinary calendar readers; the attachment preserves
    original local timezone identity, ambiguity, policies and provenance.
    """
    stamp = _utc(published_at)
    if stamp.microsecond:
        raise UnsupportedSerialisationError(
            "iCalendar timestamps require whole seconds."
        )
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Commodex//Calendar Persistence 1.0//EN",
        "CALSCALE:GREGORIAN",
    ]
    for row in schedule_rows(values, **options):
        if not row["start_utc"] or not row["end_utc"]:
            raise UnsupportedSerialisationError(
                "iCalendar export requires absolute interval boundaries."
            )
        start, end = (
            datetime.fromisoformat(row[name]) for name in ("start_utc", "end_utc")
        )
        if start.microsecond or end.microsecond or end <= start:
            raise UnsupportedSerialisationError(
                "iCalendar requires nonempty whole-second intervals."
            )
        payload = row["payload_json"].encode("utf-8")
        lines.extend(
            (
                "BEGIN:VEVENT",
                "UID:" + sha256(payload).hexdigest() + "@commodex",
                "DTSTAMP:" + stamp.strftime("%Y%m%dT%H%M%SZ"),
                "DTSTART:" + start.strftime("%Y%m%dT%H%M%SZ"),
                "DTEND:" + end.strftime("%Y%m%dT%H%M%SZ"),
                "X-COMMODEX-PAYLOAD:" + base64.b64encode(payload).decode("ascii"),
                "END:VEVENT",
            )
        )
    lines.append("END:VCALENDAR")
    folded = []
    for line in lines:
        folded.append(line[:75])
        for offset in range(75, len(line), 74):
            folded.append(" " + line[offset : offset + 74])
    result = "\r\n".join(folded) + "\r\n"
    if (
        len(result.encode())
        > (options.get("limits") or SerialisationLimits()).max_bytes
    ):
        raise InvalidCalendarPayloadError("iCalendar resource limit exceeded.")
    return result


def from_icalendar(text, **options):
    """Read Commodex concrete UTC events; other iCalendar dialects use adapters.

    Unknown properties, recurrences and floating timestamps are rejected rather
    than silently discarding contractual semantics. No URLs are fetched.
    """
    limits = options.get("limits") or SerialisationLimits()
    if type(text) is not str or len(text.encode()) > limits.max_bytes:
        raise InvalidCalendarPayloadError("iCalendar input must be bounded text.")
    lines = []
    for line in text.splitlines():
        if line.startswith((" ", "\t")):
            if not lines:
                raise InvalidCalendarPayloadError("Invalid iCalendar continuation.")
            lines[-1] += line[1:]
        else:
            lines.append(line)
    header = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Commodex//Calendar Persistence 1.0//EN",
        "CALSCALE:GREGORIAN",
    ]
    if lines[:4] != header or lines[-1:] != ["END:VCALENDAR"]:
        raise InvalidCalendarPayloadError(
            "Unsupported iCalendar profile; external schedules require an adapter."
        )
    rows, index = [], 4
    while index < len(lines) - 1:
        event = lines[index : index + 7]
        if len(event) != 7 or event[0] != "BEGIN:VEVENT" or event[-1] != "END:VEVENT":
            raise InvalidCalendarPayloadError("Malformed concrete iCalendar event.")
        properties = {}
        for line, expected in zip(
            event[1:-1], ("UID", "DTSTAMP", "DTSTART", "DTEND", "X-COMMODEX-PAYLOAD")
        ):
            name, separator, value = line.partition(":")
            if separator != ":" or name != expected:
                raise InvalidCalendarPayloadError(
                    "Unsupported iCalendar event property."
                )
            properties[name] = value
        try:
            payload = base64.b64decode(
                properties["X-COMMODEX-PAYLOAD"], validate=True
            ).decode("utf-8")
            instants = {
                name: datetime.strptime(properties[name], "%Y%m%dT%H%M%SZ").replace(
                    tzinfo=UTC
                )
                for name in ("DTSTAMP", "DTSTART", "DTEND")
            }
        except (ValueError, UnicodeError) as error:
            raise InvalidCalendarPayloadError(
                "Invalid iCalendar timestamp or attachment.", cause=error
            ) from error
        if properties["UID"] != sha256(payload.encode()).hexdigest() + "@commodex":
            raise ReferenceDataIntegrityError("iCalendar attachment identity mismatch.")
        document = loads(
            payload,
            **{
                key: value
                for key, value in options.items()
                if key != "return_documents"
            },
            return_document=True,
        )
        row = {**_index(document.value, document.context), "payload_json": payload}
        if (
            row["start_utc"] != instants["DTSTART"].isoformat()
            or row["end_utc"] != instants["DTEND"].isoformat()
        ):
            raise ReferenceDataIntegrityError(
                "iCalendar boundaries disagree with typed payload."
            )
        rows.append(row)
        if len(rows) > limits.max_records:
            raise InvalidCalendarPayloadError("iCalendar record limit exceeded.")
        index += 7
    return _read_rows(rows, **options)


__all__ = [
    "SCHEMA_VERSION",
    "CalendarDocument",
    "ExtensionBinding",
    "PersistenceContext",
    "SerialisationLimits",
    "dumps",
    "export_configuration",
    "from_arrow",
    "from_csv",
    "from_dict",
    "from_icalendar",
    "from_parquet",
    "immutable_copy",
    "import_configuration",
    "json_schema",
    "loads",
    "schedule_rows",
    "to_arrow",
    "to_csv",
    "to_dict",
    "to_icalendar",
    "to_parquet",
]
