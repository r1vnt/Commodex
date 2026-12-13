"""Base class and canonical serialisation helpers for convention provider adapters."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from ..enums import ConventionFamily, SourceType
from ..types import (
    ConventionContext,
    ConventionId,
    ConventionMetadata,
    ConventionSource,
    ConventionSpec,
    ConventionVersion,
    EffectivePeriod,
)

__all__ = [
    "AdapterError",
    "BaseConventionProvider",
    "ConventionNotFoundError",
    "parse_convention_spec",
    "serialize_convention_spec",
]


from ..exceptions import (
    ConventionNotFoundError as _ExcConventionNotFoundError,
    ConventionProviderError as _ExcConventionProviderError,
)


class AdapterError(_ExcConventionProviderError):
    """Raised when an adapter fails to load, parse, or validate external conventions."""


class ConventionNotFoundError(_ExcConventionNotFoundError, KeyError):
    """Raised when a requested convention identifier is not provided by an adapter."""


def _parse_date(value: Any, name: str) -> date | None:
    if value is None or value == "":
        return None
    if type(value) is date:
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError as exc:
            raise AdapterError(f"Invalid ISO date for {name}: {value!r}") from exc
    raise AdapterError(f"Expected ISO date string or date for {name}, got {type(value).__name__}")


def _parse_datetime(value: Any, name: str) -> datetime | None:
    if value is None or value == "":
        return None
    if type(value) is datetime:
        return value
    if isinstance(value, str):
        raw = value.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError as exc:
            raise AdapterError(f"Invalid ISO timestamp for {name}: {value!r}") from exc
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt
    raise AdapterError(f"Expected ISO datetime string for {name}, got {type(value).__name__}")


def _to_json_safe(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _to_json_safe(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [_to_json_safe(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted(_to_json_safe(v) for v in value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    return value


def parse_convention_spec(
    record: Mapping[str, Any] | ConventionSpec,
    *,
    default_source_type: SourceType = SourceType.EXTERNAL_PROVIDER,
    default_source_name: str | None = None,
) -> ConventionSpec:
    """Parse a structured mapping (e.g. JSON/CSV/dict record) into a :class:`ConventionSpec`."""
    if isinstance(record, ConventionSpec):
        return record
    if not isinstance(record, Mapping):
        raise AdapterError(f"Convention record must be a mapping or ConventionSpec, got {type(record).__name__}")

    try:
        convention_id = record["convention_id"]
        family = record["family"]
        version = record.get("version", "1")
    except KeyError as exc:
        raise AdapterError(f"Missing required convention field: {exc.args[0]}") from exc

    parameters = record.get("parameters") or {}
    if not isinstance(parameters, Mapping):
        raise AdapterError("parameters must be a mapping")

    # Effective period: supports nested dict {"start", "end"} or flat effective_from / effective_to
    eff_raw = record.get("effective_period")
    if isinstance(eff_raw, EffectivePeriod):
        effective_period = eff_raw
    elif isinstance(eff_raw, Mapping):
        effective_period = EffectivePeriod(
            start=_parse_date(eff_raw.get("start"), "effective_period.start"),
            end=_parse_date(eff_raw.get("end"), "effective_period.end"),
        )
    else:
        effective_period = EffectivePeriod(
            start=_parse_date(record.get("effective_from"), "effective_from"),
            end=_parse_date(record.get("effective_to"), "effective_to"),
        )

    published_at = _parse_datetime(record.get("published_at"), "published_at")

    req_raw = record.get("required_context") or ()
    if isinstance(req_raw, str):
        req_ctx = frozenset(part.strip() for part in req_raw.replace(";", ",").split(",") if part.strip())
    elif isinstance(req_raw, Iterable):
        req_ctx = frozenset(str(item).strip() for item in req_raw if str(item).strip())
    else:
        raise AdapterError("required_context must be an iterable or comma-separated string")

    meta_raw = record.get("metadata")
    if isinstance(meta_raw, ConventionMetadata):
        metadata = meta_raw
    elif isinstance(meta_raw, Mapping):
        sources_list: list[ConventionSource] = []
        for src in meta_raw.get("sources", ()):
            if isinstance(src, ConventionSource):
                sources_list.append(src)
            elif isinstance(src, Mapping):
                provider_name = src.get("provider") or src.get("name") or default_source_name
                if not provider_name:
                    raise AdapterError("ConventionSource requires 'provider'")
                sources_list.append(
                    ConventionSource(
                        provider=str(provider_name),
                        source_id=src.get("source_id") or src.get("reference"),
                        url=src.get("url"),
                        retrieved_at=_parse_datetime(
                            src.get("retrieved_at") or src.get("published_at"),
                            "source.retrieved_at",
                        ),
                    )
                )
        metadata = ConventionMetadata(
            description=str(meta_raw.get("description", "")),
            sources=tuple(sources_list),
        )
    else:
        description = str(record.get("description", ""))
        src_name = record.get("source_name") or record.get("provider") or default_source_name
        sources = (
            (
                ConventionSource(
                    provider=str(src_name),
                    source_id=record.get("source_id"),
                    url=record.get("source_url"),
                ),
            )
            if src_name
            else ()
        )
        metadata = ConventionMetadata(description=description, sources=sources)

    return ConventionSpec(
        convention_id=ConventionId(str(convention_id)),
        family=ConventionFamily(family),
        version=ConventionVersion(str(version)),
        parameters=dict(parameters),
        effective_period=effective_period,
        published_at=published_at,
        required_context=req_ctx,
        metadata=metadata,
    )


def serialize_convention_spec(spec: ConventionSpec) -> dict[str, Any]:
    """Serialize a :class:`ConventionSpec` into a canonical JSON-compatible dictionary."""
    if not isinstance(spec, ConventionSpec):
        raise TypeError("Expected ConventionSpec")

    payload: dict[str, Any] = {
        "convention_id": str(spec.convention_id),
        "family": spec.family.value,
        "version": str(spec.version),
        "parameters": _to_json_safe(spec.parameters),
        "effective_period": {
            "start": spec.effective_period.start.isoformat()
            if spec.effective_period.start is not None
            else None,
            "end": spec.effective_period.end.isoformat()
            if spec.effective_period.end is not None
            else None,
        },
        "published_at": spec.published_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
        if spec.published_at is not None
        else None,
        "required_context": sorted(spec.required_context),
        "metadata": {
            "description": spec.metadata.description,
            "sources": [
                {
                    "provider": s.provider,
                    "source_id": s.source_id,
                    "url": s.url,
                    "retrieved_at": s.retrieved_at.astimezone(UTC).isoformat().replace("+00:00", "Z")
                    if s.retrieved_at is not None
                    else None,
                }
                for s in spec.metadata.sources
            ],
        },
    }
    return payload


def canonical_specs_json(specs: Iterable[ConventionSpec]) -> str:
    """Produce deterministic canonical JSON bytes/text for hashing and snapshots."""
    ordered = sorted(specs, key=lambda s: (str(s.convention_id), str(s.version)))
    data = [serialize_convention_spec(spec) for spec in ordered]
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


class BaseConventionProvider(ABC):
    """Abstract base class implementing the :class:`ConventionProvider` protocol.

    External integrations (e.g. ``MyInternalConventionProvider``) can subclass this
    directly and register with ``registry.register_provider(provider)``.
    """

    def __init__(self, provider_id: str) -> None:
        if not isinstance(provider_id, str) or not provider_id.strip():
            raise ValueError("provider_id must be a non-empty string")
        self._provider_id = provider_id.strip()

    @property
    def provider_id(self) -> str:
        return self._provider_id

    @abstractmethod
    def list_conventions(
        self,
        *,
        family: ConventionFamily | None = None,
    ) -> tuple[ConventionSpec, ...]:
        """Return all conventions supplied by this provider, optionally filtered by family."""

    def get_convention(
        self,
        convention_id: str,
        *,
        context: ConventionContext | None = None,
    ) -> ConventionSpec:
        """Look up ``convention_id`` using optional ``context`` effectivity filtering."""
        target = ConventionId(convention_id)
        candidates = [
            spec for spec in self.list_conventions() if spec.convention_id == target
        ]
        if not candidates:
            raise ConventionNotFoundError(
                f"Convention {convention_id!r} not found in provider {self.provider_id!r}"
            )
        if context is not None:
            matched: list[ConventionSpec] = []
            errors: list[str] = []
            for spec in candidates:
                try:
                    spec.validate_context(context)
                except ValueError as exc:
                    errors.append(f"{spec.version}: {exc}")
                else:
                    matched.append(spec)
            if not matched:
                raise ValueError(
                    f"No applicable version for {convention_id!r} in provider {self.provider_id!r}: "
                    + "; ".join(errors)
                )
            candidates = matched

        if len(candidates) > 1:
            raise ValueError(
                f"Ambiguous convention {convention_id!r} in provider {self.provider_id!r}; "
                "supply effective context or pin a version"
            )
        return candidates[0]
