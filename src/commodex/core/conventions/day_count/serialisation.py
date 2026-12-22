"""Lossless, JSON-safe encoding for day-count contexts, results and convention references.

Calculators are code, so a :class:`DayCountConvention` is stored by id and
resolved against a registry on load, matching the ``day_count_ref`` tag used
by :mod:`commodex.core.conventions.serialisation`. Decimals and fractions are
written as strings, never floats. Dates and aware datetimes stay distinct.

Runtime-only context inputs (calendar, delivery profile, pricing context) are
live objects with no portable form. Encoding a context that sets them raises,
unless ``drop_runtime=True`` asks for them to be omitted.

This module deliberately does not import the package-level serialisation
module, which itself imports this package's registry.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import fields
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from typing import Any, Final

from ..enums import IntervalBoundary
from ..exceptions import ConventionSerialisationError
from .enums import CountBasis
from .registry import DEFAULT_REGISTRY, DayCountRegistry
from .types import DayCountContext, DayCountConvention, DayCountResult

__all__ = [
    "SCHEMA_VERSION",
    "DayCountSerialisationError",
    "context_from_dict",
    "context_to_dict",
    "convention_from_dict",
    "convention_to_dict",
    "from_dict",
    "from_json",
    "result_from_dict",
    "result_to_dict",
    "to_dict",
    "to_json",
]

SCHEMA_VERSION: Final[str] = "1"
_RUNTIME_FIELDS: Final[frozenset[str]] = frozenset({"calendar", "profile", "pricing_context"})


class DayCountSerialisationError(ConventionSerialisationError):
    """Raised when a day-count value cannot be encoded or a payload cannot be decoded."""

    default_code = "CONV_DC_SER_001"


# ---------------------------------------------------------------------------
# Scalars
# ---------------------------------------------------------------------------


def _number(value: object) -> object:
    if isinstance(value, bool):
        raise DayCountSerialisationError("Booleans are not day-count numbers")
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal):
        return {"decimal": str(value)}
    if isinstance(value, Fraction):
        return {"fraction": [value.numerator, value.denominator]}
    if isinstance(value, float):
        return {"float": repr(value)}
    raise DayCountSerialisationError(f"Cannot encode number of type {type(value).__name__}")


def _parse_number(raw: object) -> int | Decimal | Fraction | float:
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    if isinstance(raw, Mapping) and len(raw) == 1:
        (tag, payload), = raw.items()
        try:
            if tag == "decimal":
                return Decimal(str(payload))
            if tag == "fraction":
                numerator, denominator = payload
                return Fraction(int(numerator), int(denominator))
            if tag == "float":
                return float(payload)
        except (InvalidOperation, TypeError, ValueError, ZeroDivisionError) as exc:
            raise DayCountSerialisationError(f"Invalid {tag} value {payload!r}") from exc
    raise DayCountSerialisationError(f"Invalid number payload {raw!r}")


def _decimal(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _parse_decimal(raw: object) -> Decimal | None:
    if raw is None:
        return None
    try:
        return Decimal(str(raw))
    except InvalidOperation as exc:
        raise DayCountSerialisationError(f"Invalid decimal {raw!r}") from exc


def _instant(value: date | datetime) -> dict[str, str]:
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise DayCountSerialisationError("Datetimes must be timezone-aware")
        return {"datetime": value.isoformat()}
    if type(value) is date:
        return {"date": value.isoformat()}
    raise DayCountSerialisationError(f"Expected a date or datetime, got {type(value).__name__}")


def _parse_instant(raw: object) -> date | datetime:
    if isinstance(raw, Mapping) and len(raw) == 1:
        (tag, text), = raw.items()
        try:
            if tag == "date":
                return date.fromisoformat(str(text))
            if tag == "datetime":
                parsed = datetime.fromisoformat(str(text))
                if parsed.tzinfo is None:
                    raise DayCountSerialisationError("Datetimes must be timezone-aware")
                return parsed
        except ValueError as exc:
            raise DayCountSerialisationError(f"Invalid {tag} {text!r}") from exc
    raise DayCountSerialisationError(f"Invalid date payload {raw!r}")


def _opt_date(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


def _parse_opt_date(raw: object) -> date | None:
    if raw is None:
        return None
    try:
        return date.fromisoformat(str(raw))
    except ValueError as exc:
        raise DayCountSerialisationError(f"Invalid date {raw!r}") from exc


def _envelope(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {"type": kind, "schema_version": SCHEMA_VERSION, **payload}


def _open(data: Mapping[str, Any], kind: str, allowed: frozenset[str]) -> Mapping[str, Any]:
    if not isinstance(data, Mapping):
        raise DayCountSerialisationError("Expected a mapping payload")
    if data.get("type") != kind:
        raise DayCountSerialisationError(f"Expected type {kind!r}, got {data.get('type')!r}")
    if str(data.get("schema_version")) != SCHEMA_VERSION:
        raise DayCountSerialisationError(
            f"Unsupported schema_version {data.get('schema_version')!r}",
            requested_version=data.get("schema_version"),
            available_versions=(SCHEMA_VERSION,),
        )
    if unknown := data.keys() - allowed - {"type", "schema_version"}:
        raise DayCountSerialisationError(f"Unknown fields {sorted(unknown)} in {kind}")
    return data


# ---------------------------------------------------------------------------
# Conventions
# ---------------------------------------------------------------------------


def convention_to_dict(convention: DayCountConvention) -> dict[str, Any]:
    """Store a convention by id. Its calculators are restored from a registry."""
    if not isinstance(convention, DayCountConvention):
        raise TypeError("Expected DayCountConvention")
    return _envelope("day_count_convention", {"convention_id": convention.convention_id})


def convention_from_dict(
    data: Mapping[str, Any], *, registry: DayCountRegistry = DEFAULT_REGISTRY
) -> DayCountConvention:
    payload = _open(data, "day_count_convention", frozenset({"convention_id"}))
    try:
        return registry.get(str(payload["convention_id"]))
    except (KeyError, ValueError) as exc:
        raise DayCountSerialisationError(
            f"Cannot resolve day-count convention {payload.get('convention_id')!r}",
            convention_id=payload.get("convention_id"),
        ) from exc


# ---------------------------------------------------------------------------
# Contexts
# ---------------------------------------------------------------------------

_CONTEXT_FIELDS: Final[frozenset[str]] = frozenset(
    f.name for f in fields(DayCountContext) if f.name not in _RUNTIME_FIELDS
)


def context_to_dict(context: DayCountContext, *, drop_runtime: bool = False) -> dict[str, Any]:
    """Encode the portable contract inputs of a context. Unset fields are omitted."""
    if not isinstance(context, DayCountContext):
        raise TypeError("Expected DayCountContext")
    live = sorted(name for name in _RUNTIME_FIELDS if getattr(context, name) is not None)
    if live and not drop_runtime:
        raise DayCountSerialisationError(
            f"Context fields {live} hold live objects; pass drop_runtime=True to omit them",
            field=live[0],
        )
    out: dict[str, Any] = {}
    for name in sorted(_CONTEXT_FIELDS):
        value = getattr(context, name)
        if value is None:
            continue
        if name == "denominator":
            out[name] = value if isinstance(value, str) else _number(value)
        elif name == "reference_periods":
            out[name] = [[a.isoformat(), b.isoformat()] for a, b in value]
        elif name == "boundary":
            out[name] = str(IntervalBoundary(value))
        elif isinstance(value, date):
            out[name] = value.isoformat()
        else:
            out[name] = value
    return _envelope("day_count_context", out)


def context_from_dict(data: Mapping[str, Any]) -> DayCountContext:
    payload = _open(data, "day_count_context", _CONTEXT_FIELDS)
    kwargs: dict[str, Any] = {}
    for name in _CONTEXT_FIELDS & payload.keys():
        raw = payload[name]
        if name == "denominator":
            kwargs[name] = raw if isinstance(raw, str) else _parse_number(raw)
        elif name == "reference_periods":
            try:
                kwargs[name] = tuple(
                    (date.fromisoformat(a), date.fromisoformat(b)) for a, b in raw
                )
            except (TypeError, ValueError) as exc:
                raise DayCountSerialisationError("Invalid reference_periods") from exc
        elif name == "boundary":
            kwargs[name] = IntervalBoundary(raw)
        elif name in ("next_coupon_date", "reference_start", "reference_end", "maturity_date"):
            kwargs[name] = _parse_opt_date(raw)
        elif name in ("end_of_month", "is_maturity"):
            if not isinstance(raw, bool):
                raise DayCountSerialisationError(f"{name} must be a boolean")
            kwargs[name] = raw
        elif name == "frequency":
            if isinstance(raw, bool) or not isinstance(raw, int):
                raise DayCountSerialisationError("frequency must be an integer")
            kwargs[name] = raw
        else:  # pragma: no cover - guards future DayCountContext fields
            kwargs[name] = raw
    return DayCountContext(**kwargs)


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------

_DECIMAL_RESULT_FIELDS: Final[tuple[str, ...]] = (
    "elapsed_seconds", "hours", "year_fraction", "weighted_exposure",
)
_INT_RESULT_FIELDS: Final[tuple[str, ...]] = ("actual_days", "convention_days", "eligible_days")
_TEXT_RESULT_FIELDS: Final[tuple[str, ...]] = ("calendar_id", "calendar_version")
_RESULT_FIELDS: Final[frozenset[str]] = frozenset(f.name for f in fields(DayCountResult))


def result_to_dict(result: DayCountResult) -> dict[str, Any]:
    """Encode a result. ``weighted_exposure`` is stored as given, never recomputed."""
    if not isinstance(result, DayCountResult):
        raise TypeError("Expected DayCountResult")
    out: dict[str, Any] = {
        "convention_id": result.convention_id,
        "start": _instant(result.start),
        "end": _instant(result.end),
        "basis": None if result.basis is None else str(CountBasis(result.basis)),
    }
    for name in _INT_RESULT_FIELDS + _TEXT_RESULT_FIELDS:
        out[name] = getattr(result, name)
    for name in _DECIMAL_RESULT_FIELDS:
        out[name] = _decimal(getattr(result, name))
    return _envelope("day_count_result", out)


def result_from_dict(data: Mapping[str, Any]) -> DayCountResult:
    payload = _open(data, "day_count_result", _RESULT_FIELDS)
    if "convention_id" not in payload:
        raise DayCountSerialisationError("day_count_result requires convention_id")
    kwargs: dict[str, Any] = {
        "convention_id": str(payload["convention_id"]),
        "start": _parse_instant(payload.get("start")),
        "end": _parse_instant(payload.get("end")),
    }
    if payload.get("basis") is not None:
        kwargs["basis"] = CountBasis(payload["basis"])
    for name in _INT_RESULT_FIELDS:
        raw = payload.get(name)
        if raw is not None and (isinstance(raw, bool) or not isinstance(raw, int)):
            raise DayCountSerialisationError(f"{name} must be an integer")
        kwargs[name] = raw
    for name in _TEXT_RESULT_FIELDS:
        kwargs[name] = payload.get(name)
    for name in _DECIMAL_RESULT_FIELDS:
        kwargs[name] = _parse_decimal(payload.get(name))
    return DayCountResult(**kwargs)


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------


def to_dict(value: DayCountConvention | DayCountContext | DayCountResult, **options: Any) -> dict[str, Any]:
    """Encode any supported day-count value. Options pass to the specific encoder."""
    if isinstance(value, DayCountConvention):
        return convention_to_dict(value)
    if isinstance(value, DayCountContext):
        return context_to_dict(value, **options)
    if isinstance(value, DayCountResult):
        return result_to_dict(value)
    raise DayCountSerialisationError(f"Unsupported day-count value {type(value).__name__}")


def from_dict(
    data: Mapping[str, Any], *, registry: DayCountRegistry = DEFAULT_REGISTRY
) -> DayCountConvention | DayCountContext | DayCountResult:
    """Decode a payload by its ``type`` tag."""
    kind = data.get("type") if isinstance(data, Mapping) else None
    if kind == "day_count_convention":
        return convention_from_dict(data, registry=registry)
    if kind == "day_count_context":
        return context_from_dict(data)
    if kind == "day_count_result":
        return result_from_dict(data)
    raise DayCountSerialisationError(f"Unknown day-count payload type {kind!r}")


def to_json(
    value: DayCountConvention | DayCountContext | DayCountResult,
    *,
    indent: int | None = None,
    **options: Any,
) -> str:
    """Encode to canonical JSON (sorted keys)."""
    return json.dumps(to_dict(value, **options), sort_keys=True, indent=indent)


def from_json(
    text: str | bytes, *, registry: DayCountRegistry = DEFAULT_REGISTRY
) -> DayCountConvention | DayCountContext | DayCountResult:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DayCountSerialisationError(f"Invalid JSON: {exc}") from exc
    return from_dict(data, registry=registry)
