"""Auditable calendar results, source citations and reproducible data-only exports.

Hashing records integrity; it never upgrades independent/official verification.
Source URLs are citations only: this module performs no downloads or code imports
from payloads. Times are supplied explicitly; runtime timezone versions are observed
only when requested. Legacy source/query fields remain usable through core.types.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping
from dataclasses import fields, is_dataclass, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
from fractions import Fraction
from hashlib import sha256
from types import MappingProxyType
from zoneinfo import ZoneInfo

from . import types as ct
from .enums import ALL_CALENDAR_ENUMS, VerificationStatus
from .exceptions import InvalidCalendarPayloadError, ReferenceDataIntegrityError

CalendarProvenance = ct.CalendarProvenance
CalculationStep = ct.CalculationStep
CalendarResult = ct.CalendarResult
_RECORDS = {
    name: getattr(ct, name) for name in ct.__all__ if is_dataclass(getattr(ct, name))
}
_ENUMS = {cls.__name__: cls for cls in ALL_CALENDAR_ENUMS}
_MAX_DEPTH, _MAX_NODES, _MAX_BYTES = 64, 100_000, 4_194_304


def freeze_audit_value(value: object) -> object:
    """Detach mutable containers and calendar records; reject executable values."""
    active: set[int] = set()
    memo: dict[int, object] = {}
    nodes = 0

    def freeze(item: object, depth: int) -> object:
        nonlocal nodes
        nodes += 1
        if depth > _MAX_DEPTH or nodes > _MAX_NODES:
            raise ValueError("Audit value exceeds recursion/node limits.")
        if item is None or isinstance(
            item,
            (str, bool, int, bytes, Enum, date, time, timedelta, Fraction, ZoneInfo),
        ):
            if isinstance(item, (str, bytes)) and len(item) > _MAX_BYTES:
                raise ValueError("Audit scalar exceeds the resource limit.")
            return item
        if isinstance(item, float):
            if not math.isfinite(item):
                raise ValueError("Nonfinite audit values are forbidden.")
            return item
        if isinstance(item, Decimal):
            if not item.is_finite():
                raise ValueError("Nonfinite audit values are forbidden.")
            return item
        key = id(item)
        if key in active:
            raise ValueError("Recursive audit values are forbidden.")
        if key in memo:
            return memo[key]
        active.add(key)
        result: object
        if isinstance(item, Mapping):
            if any(type(name) is not str for name in item):
                raise TypeError("Audit mappings require string keys.")
            result = MappingProxyType(
                {name: freeze(child, depth + 1) for name, child in item.items()}
            )
        elif isinstance(item, (list, tuple)):
            result = tuple(freeze(child, depth + 1) for child in item)
        elif isinstance(item, (set, frozenset)):
            result = frozenset(freeze(child, depth + 1) for child in item)
        elif (
            is_dataclass(item)
            and not isinstance(item, type)
            and _RECORDS.get(type(item).__name__) is type(item)
        ):
            params = vars(type(item)).get("__dataclass_params__")
            if not getattr(params, "frozen", False):
                raise TypeError("Audit records must be frozen.")
            result = object.__new__(type(item))
            for attribute in fields(item):
                object.__setattr__(
                    result,
                    attribute.name,
                    freeze(getattr(item, attribute.name), depth + 1),
                )
        else:
            raise TypeError(
                "Unsupported audit value; supply immutable calendar records or data containers."
            )
        active.remove(key)
        memo[key] = result
        return result

    return freeze(value, 0)


def _encode(value: object, depth: int = 0) -> object:
    if depth > _MAX_DEPTH:
        raise ValueError("Audit encoding exceeds the recursion limit.")
    if isinstance(value, Enum):
        if _ENUMS.get(type(value).__name__) is not type(value):
            raise TypeError("Unknown audit enumeration.")
        return {"type": "enum", "name": type(value).__name__, "value": value.value}
    if value is None or type(value) in (bool, int, str, float):
        return value
    if isinstance(value, datetime):
        return {"type": "datetime", "value": value.isoformat(), "fold": value.fold}
    if type(value) is date or type(value) is time:
        return {"type": type(value).__name__, "value": value.isoformat()}
    if isinstance(value, timedelta):
        return {
            "type": "timedelta",
            "days": value.days,
            "seconds": value.seconds,
            "microseconds": value.microseconds,
        }
    if isinstance(value, (Decimal, Fraction, ZoneInfo)):
        return {"type": type(value).__name__, "value": str(value)}
    if isinstance(value, bytes):
        return {"type": "bytes", "value": value.hex()}
    if isinstance(value, Mapping):
        return {
            "type": "mapping",
            "items": {
                name: _encode(item, depth + 1) for name, item in sorted(value.items())
            },
        }
    if isinstance(value, tuple):
        return {"type": "tuple", "items": [_encode(item, depth + 1) for item in value]}
    if isinstance(value, frozenset):
        return {
            "type": "frozenset",
            "items": sorted(
                (_encode(item, depth + 1) for item in value), key=_canonical
            ),
        }
    if is_dataclass(value) and _RECORDS.get(type(value).__name__) is type(value):
        return {
            "type": "record",
            "name": type(value).__name__,
            "fields": {
                attribute.name: _encode(getattr(value, attribute.name), depth + 1)
                for attribute in fields(value)
                if attribute.init
            },
        }
    raise TypeError("Unsupported audit encoding.")


def _canonical(value: object) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def audit_content_hash(value: object) -> str:
    return sha256(_canonical(_encode(value)).encode("utf-8")).hexdigest()


def merge_provenance(
    sources: Iterable[ct.CalendarProvenance],
) -> tuple[ct.CalendarProvenance, ...]:
    if isinstance(sources, (str, bytes)):
        raise TypeError("Supply a sequence of CalendarProvenance records.")
    result: list[ct.CalendarProvenance] = []
    hashes: dict[tuple[str | None, ...], str] = {}
    for source in sources:
        if not isinstance(source, CalendarProvenance):
            raise TypeError("Expected CalendarProvenance.")
        identity = (
            source.source_id,
            source.source_version,
            source.document_version,
            source.document_section,
        )
        if source.content_hash is not None:
            if identity in hashes and hashes[identity] != source.content_hash:
                raise ReferenceDataIntegrityError(
                    "Conflicting content hashes claim the same source/document version."
                )
            hashes[identity] = source.content_hash
        if source not in result:
            frozen = freeze_audit_value(source)
            if not isinstance(frozen, ct.CalendarProvenance):
                raise TypeError("Provenance freezing must preserve its record type.")
            result.append(frozen)
    return tuple(result)


def _source_ids(sources: Iterable[ct.CalendarProvenance]) -> tuple[str, ...]:
    identifiers = []
    for source in sources:
        if not isinstance(source.source_id, str) or not source.source_id:
            raise TypeError("Provenance requires a validated source identity.")
        identifiers.append(source.source_id)
    return tuple(dict.fromkeys(identifiers))


def _bytes(content: str | bytes) -> bytes:
    if isinstance(content, str):
        return content.encode("utf-8")
    if isinstance(content, bytes):
        return content
    raise TypeError("Source content must be bytes or UTF-8 text.")


def with_content_hash(
    source: ct.CalendarProvenance, content: str | bytes
) -> ct.CalendarProvenance:
    if not isinstance(source, CalendarProvenance):
        raise TypeError("Expected CalendarProvenance.")
    digest = sha256(_bytes(content)).hexdigest()
    # Content hashing is not independent review or official standards verification.
    return replace(source, content_hash=digest, checksum=digest)


def verify_source_content(source: ct.CalendarProvenance, content: str | bytes) -> bool:
    if not isinstance(source, CalendarProvenance) or source.content_hash is None:
        raise ReferenceDataIntegrityError(
            "A declared SHA-256 content_hash is required."
        )
    if sha256(_bytes(content)).hexdigest() != source.content_hash:
        raise ReferenceDataIntegrityError(
            "Source bytes differ from the declared content hash."
        )
    return True


def timezone_provenance(
    timezone: str | ZoneInfo,
    *,
    version: str | None = None,
    retrieved_at: datetime | ct.UTCTimestamp | None = None,
) -> ct.CalendarProvenance:
    from .timezones import get_timezone, timezone_data_version

    zone = get_timezone(timezone)
    observed: str | None = timezone_data_version() if version is None else version
    observed = None if observed == "system-zoneinfo" else observed
    return CalendarProvenance(
        source_id="TZDB.INSTALLED",
        source_name="Installed timezone database",
        document_version=observed,
        document_section=str(zone),
        retrieved_at=retrieved_at,
        verification_status=VerificationStatus.UNVERIFIED,
        notes=(
            "Runtime version observation; no publisher document or independent verification is asserted.",
        ),
    )


def create_result(
    value: object,
    *,
    calendar_id: str,
    calendar_version: str,
    calculation_method: str,
    inputs: Mapping[str, object] | None = None,
    parameters: Mapping[str, object] | None = None,
    calculation_trace: Iterable[ct.CalculationStep] = (),
    provenance: Iterable[ct.CalendarProvenance] = (),
    as_of: datetime | ct.UTCTimestamp | None = None,
    timezone: str | None = None,
    timezone_data_version: str | None = None,
    warnings: Iterable[str] = (),
    is_projected: bool = False,
    definition_hash: str | None = None,
    policy_hash: str | None = None,
    registry_hash: str | None = None,
    applied_overrides: Iterable[ct.CalendarOverride] = (),
) -> ct.CalendarResult:
    sources = merge_provenance(provenance)
    trace = tuple(calculation_trace)
    if not trace:
        trace = (
            CalculationStep(
                0,
                calculation_method,
                {} if inputs is None else inputs,
                {} if parameters is None else parameters,
                value,
                calendar_id,
                calendar_version,
                _source_ids(sources),
            ),
        )
    if timezone is not None and timezone_data_version is None:
        from .timezones import timezone_data_version as installed_version

        timezone_data_version = installed_version()
        if timezone_data_version == "system-zoneinfo":
            timezone_data_version = None
            warnings = (
                *warnings,
                "Installed timezone database release could not be identified.",
            )
    return CalendarResult(
        value=value,
        calendar_id=calendar_id,
        calendar_version=calendar_version,
        calculation_method=calculation_method,
        calculation_trace=trace,
        as_of=as_of
        if as_of is None or isinstance(as_of, ct.UTCTimestamp)
        else ct.UTCTimestamp(as_of),
        timezone=timezone,
        timezone_data_version=timezone_data_version,
        is_projected=is_projected,
        warnings=tuple(warnings),
        provenance=sources,
        definition_hash=definition_hash,
        policy_hash=policy_hash,
        registry_hash=registry_hash,
        applied_overrides=tuple(applied_overrides),
    )


def from_policy_result(
    result: object,
    *,
    calculation_method: str,
    inputs: Mapping[str, object] | None = None,
    parameters: Mapping[str, object] | None = None,
    timezone: str | None = None,
    timezone_data_version: str | None = None,
    amendment_decisions: Iterable[Mapping[str, object]] = (),
    calculation_steps: Iterable[ct.CalculationStep] = (),
) -> ct.CalendarResult:
    from .policies import CalculationResult

    if not isinstance(result, CalculationResult):
        raise TypeError("Expected a policy CalculationResult.")
    if result.calendar_id is None or result.version is None:
        raise ValueError(
            "Calendar identity/version is required for a calendar audit result."
        )
    sources = merge_provenance(result.provenance)
    ids = _source_ids(sources)
    trace = [
        CalculationStep(
            0,
            "calendar_selection",
            {} if inputs is None else inputs,
            {
                "as_of": result.as_of,
                "registry_hash": result.registry_hash,
                "definition_hash": result.definition_hash,
                "effective_calendar_versions": result.calendar_versions,
            },
            {"calendar_id": result.calendar_id, "calendar_version": result.version},
            result.calendar_id,
            result.version,
            ids,
        )
    ]
    warnings = []
    if inputs is None:
        warnings.append(
            "Original calculation inputs were not supplied; use calculate_audited for the complete execution trace."
        )
    for decision in result.decisions:
        status = (
            "warning"
            if decision.code
            in {"projection_used", "provenance_missing", "publication_unknown"}
            or "fallback" in decision.code
            else "applied"
        )
        trace.append(
            CalculationStep(
                len(trace),
                "policy." + decision.code,
                parameters={"reason": decision.reason},
                calendar_id=result.calendar_id,
                calendar_version=result.version,
                source_ids=ids,
                status=status,
                reason=decision.reason,
            )
        )
        if status == "warning":
            warnings.append(decision.code + ": " + decision.reason)
    for amendment in amendment_decisions:
        if not isinstance(amendment, Mapping) or amendment.get("status") not in {
            "applied",
            "rejected",
        }:
            raise ValueError(
                "Amendment decisions require explicit applied/rejected status."
            )
        reason = amendment.get("reason")
        if reason is not None and not isinstance(reason, str):
            raise TypeError("Amendment decision reasons must be text or unknown.")
        trace.append(
            CalculationStep(
                len(trace),
                "override_selection",
                parameters=amendment,
                calendar_id=result.calendar_id,
                calendar_version=result.version,
                status=str(amendment["status"]),
                reason=reason,
            )
        )
    for step in calculation_steps:
        if not isinstance(step, CalculationStep):
            raise TypeError("Expected CalculationStep.")
        trace.append(replace(step, index=len(trace)))
    trace.append(
        CalculationStep(
            len(trace),
            calculation_method,
            {} if inputs is None else inputs,
            {
                "policy_hash": result.policy_hash,
                "mode": result.mode.value,
                **({} if parameters is None else parameters),
            },
            result.value,
            result.calendar_id,
            result.version,
            ids,
        )
    )
    return create_result(
        result.value,
        calendar_id=result.calendar_id,
        calendar_version=result.version,
        calculation_method=calculation_method,
        calculation_trace=trace,
        provenance=sources,
        as_of=result.as_of,
        timezone=timezone,
        timezone_data_version=timezone_data_version,
        warnings=warnings,
        is_projected=any(d.code == "projection_used" for d in result.decisions),
        policy_hash=result.policy_hash,
        registry_hash=result.registry_hash,
        definition_hash=result.definition_hash,
    )


def from_rule_result(
    result: object,
    *,
    calendar_id: str,
    calendar_version: str,
    provenance: Iterable[ct.CalendarProvenance] = (),
    as_of: datetime | ct.UTCTimestamp | None = None,
    timezone: str | None = None,
) -> ct.CalendarResult:
    from .date_rules import RuleResult

    if not isinstance(result, RuleResult):
        raise TypeError("Expected RuleResult.")
    sources = merge_provenance(provenance)
    ids = _source_ids(sources)
    definition_step = CalculationStep(
        0,
        "date_rule_definition",
        inputs={"context": result.context},
        parameters={"definition": result.definition, "event_order": result.event_order},
        output={"definition_hash": result.definition_hash},
        calendar_id=calendar_id,
        calendar_version=calendar_version,
        source_ids=ids,
    )
    steps = (
        definition_step,
        *tuple(
            CalculationStep(
                index + 1,
                step.rule_type,
                {"anchor": step.input},
                {"event": step.event, "calendar": step.calendar, **dict(step.details)},
                step.output,
                calendar_id,
                calendar_version,
                ids,
                "calculated" if step.status == "ok" else "rejected",
                None if step.status == "ok" else step.status,
            )
            for index, step in enumerate(result.trace)
        ),
    )
    return create_result(
        result.value,
        calendar_id=calendar_id,
        calendar_version=calendar_version,
        calculation_method="declarative_date_rule",
        calculation_trace=steps,
        provenance=sources,
        as_of=result.context.get("as_of") if as_of is None else as_of,
        timezone=result.context.get("timezone") if timezone is None else timezone,
        definition_hash=result.definition_hash,
    )


def from_historical_reconstruction(
    reconstruction: object,
    value: object,
    *,
    calculation_method: str,
    effective_date: date | None = None,
    parameters: Mapping[str, object] | None = None,
) -> ct.CalendarResult:
    """Audit the current historical resolver at an explicit effective date.

    Amendments live in immutable calendar versions; their publication availability
    and precedence are captured separately from the selected version's recorded time.
    """
    from .historical import HistoricalCalendar
    from .policies import _sources
    from .versioning import resolve_overrides

    if not isinstance(reconstruction, HistoricalCalendar):
        raise TypeError("Expected HistoricalCalendar.")
    if type(effective_date) is not date:
        raise TypeError("An explicit effective_date is required.")
    view = reconstruction.resolve(effective_date)
    definition = getattr(view, "definition", view)
    if not isinstance(definition, ct.CalendarDefinition):
        raise TypeError("Historical audit requires a CalendarDefinition snapshot.")
    sources = merge_provenance(
        p for p in _sources(definition, effective_date) if p is not None
    )
    ids = _source_ids(sources)
    cutoff = reconstruction.as_of
    recorded = reconstruction.recorded_as_of
    version = definition.version
    metadata = (
        next(
            (
                r.version
                for r in reconstruction.history.records
                if r.version.version_id == version
            ),
            None,
        )
        if reconstruction.history
        else None
    )
    trace = [
        CalculationStep(
            0,
            "historical_reconstruction",
            {"effective_date": effective_date},
            {
                "published_as_of": None if cutoff is None else cutoff.value,
                "recorded_as_of": None if recorded is None else recorded.value,
                "version_metadata": metadata,
            },
            {"calendar_id": definition.calendar_id, "version_id": version},
            definition.calendar_id,
            version,
            ids,
        )
    ]
    eligible = tuple(
        ov
        for ov in definition.overrides
        if ov.effective_date == effective_date
        and (
            cutoff is None or ov.published_at is not None and ov.published_at <= cutoff
        )
    )
    applied = resolve_overrides(eligible, as_of=cutoff)
    for override in eligible:
        selected = override in applied
        trace.append(
            CalculationStep(
                len(trace),
                "historical_override",
                parameters={
                    "amendment_id": override.reason,
                    "published_at": override.published_at,
                },
                calendar_id=definition.calendar_id,
                calendar_version=version,
                status="applied" if selected else "rejected",
                reason="publication_and_revision_precedence",
            )
        )
    trace.append(
        CalculationStep(
            len(trace),
            calculation_method,
            {"effective_date": effective_date},
            {} if parameters is None else parameters,
            value,
            definition.calendar_id,
            version,
            ids,
        )
    )
    warnings = tuple(sorted(reconstruction.warnings))
    if recorded is not None and cutoff is not None and recorded > cutoff:
        warnings = (
            *warnings,
            "Explicit later recorded_as_of: hindsight/backfill reconstruction.",
        )
    return create_result(
        value,
        calendar_id=definition.calendar_id,
        calendar_version=version,
        calculation_method=calculation_method,
        calculation_trace=trace,
        provenance=sources,
        as_of=cutoff,
        is_projected=reconstruction.is_projected,
        definition_hash=definition.definition_hash(),
        warnings=warnings,
        timezone=definition.timezone,
        applied_overrides=applied,
    )


def verify_result_integrity(
    result: ct.CalendarResult, expected_hash: str | None = None
) -> bool:
    if not isinstance(result, CalendarResult):
        raise TypeError("Expected CalendarResult.")
    try:
        if any(
            step.content_hash != audit_content_hash(step)
            for step in result.calculation_trace
        ):
            raise ReferenceDataIntegrityError("Calculation-step content hash mismatch.")
        if (
            result.result_hash != audit_content_hash(result)
            or expected_hash is not None
            and result.result_hash != expected_hash
        ):
            raise ReferenceDataIntegrityError("Calendar-result content hash mismatch.")
    except (TypeError, ValueError) as error:
        if isinstance(error, ReferenceDataIntegrityError):
            raise
        raise ReferenceDataIntegrityError(
            "Malformed or recursive calculation audit.", cause=error
        ) from error
    return True


def result_to_dict(result: ct.CalendarResult) -> dict[str, object]:
    verify_result_integrity(result)
    encoded = _encode(result)
    if not isinstance(encoded, dict) or not isinstance(encoded.get("fields"), dict):
        raise TypeError("Calendar result encoding must contain record fields.")
    return {
        "schema_version": "1.0",
        **encoded["fields"],
        "result_hash": result.result_hash,
    }


def result_to_json(result: ct.CalendarResult) -> str:
    text = _canonical(result_to_dict(result))
    if len(text.encode("utf-8")) > _MAX_BYTES:
        raise InvalidCalendarPayloadError("Audit JSON exceeds the resource limit.")
    return text


def _decode(value: object, depth: int = 0, count: list[int] | None = None) -> object:
    count = [0] if count is None else count
    count[0] += 1
    if depth > _MAX_DEPTH or count[0] > _MAX_NODES:
        raise InvalidCalendarPayloadError(
            "Audit payload exceeds recursion/node limits."
        )
    if value is None or type(value) in (str, int, bool):
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise InvalidCalendarPayloadError("Nonfinite audit payload.")
        return value
    if not isinstance(value, Mapping):
        raise InvalidCalendarPayloadError(
            "Audit values require explicit type envelopes."
        )
    kind = value.get("type")
    shapes = {
        "datetime": {"type", "value", "fold"},
        "date": {"type", "value"},
        "time": {"type", "value"},
        "timedelta": {"type", "days", "seconds", "microseconds"},
        "Decimal": {"type", "value"},
        "Fraction": {"type", "value"},
        "ZoneInfo": {"type", "value"},
        "bytes": {"type", "value"},
        "mapping": {"type", "items"},
        "tuple": {"type", "items"},
        "frozenset": {"type", "items"},
        "enum": {"type", "name", "value"},
        "record": {"type", "name", "fields"},
    }
    if type(kind) is not str or kind not in shapes or set(value) - shapes[kind]:
        raise InvalidCalendarPayloadError("Unknown audit type or envelope fields.")
    if kind == "datetime":
        return datetime.fromisoformat(value["value"]).replace(fold=value.get("fold", 0))
    if kind in {"date", "time"}:
        return (date if kind == "date" else time).fromisoformat(value["value"])
    if kind == "timedelta":
        return timedelta(
            days=value["days"],
            seconds=value["seconds"],
            microseconds=value["microseconds"],
        )
    if kind in {"Decimal", "Fraction", "ZoneInfo"}:
        if kind == "ZoneInfo" and (
            type(value.get("value")) is not str or len(value["value"]) > 255
        ):
            raise InvalidCalendarPayloadError("Invalid timezone database identifier.")
        return {"Decimal": Decimal, "Fraction": Fraction, "ZoneInfo": ZoneInfo}[kind](
            value["value"]
        )
    if kind == "bytes":
        return bytes.fromhex(value["value"])
    if kind == "mapping":
        if not isinstance(value.get("items"), Mapping) or any(
            type(key) is not str for key in value["items"]
        ):
            raise InvalidCalendarPayloadError(
                "Audit mapping items require string-keyed data."
            )
        return {
            name: _decode(item, depth + 1, count)
            for name, item in value["items"].items()
        }
    if kind in {"tuple", "frozenset"}:
        if not isinstance(value.get("items"), (list, tuple)):
            raise InvalidCalendarPayloadError("Audit sequence items require an array.")
        values = (_decode(item, depth + 1, count) for item in value["items"])
        return tuple(values) if kind == "tuple" else frozenset(values)
    if kind == "enum":
        if value.get("name") not in _ENUMS:
            raise InvalidCalendarPayloadError(
                "Unknown audit enum; dynamic imports are forbidden."
            )
        return _ENUMS[value["name"]].from_wire(value["value"])
    if kind == "record":
        name = value.get("name")
        if not isinstance(name, str):
            raise InvalidCalendarPayloadError("Audit record names must be text.")
        cls = _RECORDS.get(name)
        if cls is None or not isinstance(value.get("fields"), Mapping):
            raise InvalidCalendarPayloadError(
                "Unknown audit record; dynamic imports are forbidden."
            )
        allowed = {f.name for f in fields(cls) if f.init}
        if set(value["fields"]) - allowed:
            raise InvalidCalendarPayloadError("Unknown audit record fields.")
        return cls(
            **{
                name: _decode(item, depth + 1, count)
                for name, item in value["fields"].items()
            }
        )
    raise InvalidCalendarPayloadError("Unknown audit value type.")


def result_from_dict(document: Mapping[str, object]) -> ct.CalendarResult:
    if not isinstance(document, Mapping) or document.get("schema_version") != "1.0":
        raise InvalidCalendarPayloadError("Unknown calendar-result schema.")
    allowed = {f.name for f in fields(CalendarResult) if f.init}
    if set(document) - allowed - {"schema_version", "result_hash"}:
        raise InvalidCalendarPayloadError("Unknown calendar-result fields.")
    if "result_hash" not in document:
        raise InvalidCalendarPayloadError("Calendar-result checksum is required.")
    try:
        result = _decode(
            {
                "type": "record",
                "name": "CalendarResult",
                "fields": {
                    name: value for name, value in document.items() if name in allowed
                },
            }
        )
        if not isinstance(result, ct.CalendarResult) or not isinstance(
            document["result_hash"], str
        ):
            raise InvalidCalendarPayloadError(
                "Expected a calendar result and checksum text."
            )
        verify_result_integrity(result, document["result_hash"])
        return result
    except (KeyError, TypeError, ValueError, ArithmeticError) as error:
        if isinstance(
            error, (InvalidCalendarPayloadError, ReferenceDataIntegrityError)
        ):
            raise
        raise InvalidCalendarPayloadError(
            "Malformed calendar audit payload.", cause=error
        ) from error


def result_from_json(text: str) -> ct.CalendarResult:
    if type(text) is not str or len(text.encode("utf-8")) > _MAX_BYTES:
        raise InvalidCalendarPayloadError("Audit JSON must be bounded UTF-8 text.")

    def pairs(values: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in values:
            if key in result:
                raise InvalidCalendarPayloadError("Duplicate audit JSON key.")
            result[key] = value
        return result

    try:
        document = json.loads(
            text,
            object_pairs_hook=pairs,
            parse_constant=lambda value: (_ for _ in ()).throw(
                InvalidCalendarPayloadError("Nonfinite audit JSON number.")
            ),
        )
    except (ValueError, RecursionError) as error:
        if isinstance(error, InvalidCalendarPayloadError):
            raise
        raise InvalidCalendarPayloadError(
            "Malformed calendar audit JSON.", cause=error
        ) from error
    return result_from_dict(document)


__all__ = [
    "CalculationStep",
    "CalendarProvenance",
    "CalendarResult",
    "audit_content_hash",
    "create_result",
    "freeze_audit_value",
    "from_historical_reconstruction",
    "from_policy_result",
    "from_rule_result",
    "merge_provenance",
    "result_from_dict",
    "result_from_json",
    "result_to_dict",
    "result_to_json",
    "timezone_provenance",
    "verify_result_integrity",
    "verify_source_content",
    "with_content_hash",
]
