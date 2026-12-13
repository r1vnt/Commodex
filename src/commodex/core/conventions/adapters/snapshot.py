"""Immutable reproducible versioned convention snapshot provider."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ...calendar.types import UTCTimestamp
from ..enums import ConventionFamily
from ..protocols import ConventionProvider
from ..types import ConventionSpec
from .base import (
    AdapterError,
    BaseConventionProvider,
    canonical_specs_json,
    parse_convention_spec,
    serialize_convention_spec,
)

__all__ = [
    "ConventionSnapshotManifest",
    "SnapshotConventionProvider",
]


def _sha256_for_specs(specs: Iterable[ConventionSpec]) -> str:
    canonical = canonical_specs_json(specs)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ConventionSnapshotManifest:
    """Audit manifest describing a reproducible versioned convention snapshot."""

    snapshot_id: str
    provider_id: str
    created_at: UTCTimestamp
    content_hash: str
    convention_count: int
    source_provider_ids: tuple[str, ...] = ()
    schema_version: str = "1.0"
    notes: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.snapshot_id, str) or not self.snapshot_id.strip():
            raise ValueError("snapshot_id must be a non-empty string")
        if not isinstance(self.provider_id, str) or not self.provider_id.strip():
            raise ValueError("provider_id must be a non-empty string")
        if isinstance(self.created_at, datetime):
            object.__setattr__(self, "created_at", UTCTimestamp(self.created_at))
        elif not isinstance(self.created_at, UTCTimestamp):
            raise TypeError("created_at must be UTCTimestamp or timezone-aware datetime")
        if not isinstance(self.content_hash, str) or len(self.content_hash.strip()) != 64:
            raise ValueError("content_hash must be a 64-character SHA-256 hex digest")
        if isinstance(self.convention_count, bool) or not isinstance(self.convention_count, int):
            raise TypeError("convention_count must be an int")
        if self.convention_count < 0:
            raise ValueError("convention_count must be non-negative")
        object.__setattr__(self, "snapshot_id", self.snapshot_id.strip())
        object.__setattr__(self, "provider_id", self.provider_id.strip())
        object.__setattr__(self, "content_hash", self.content_hash.strip().lower())
        object.__setattr__(
            self,
            "source_provider_ids",
            tuple(str(p).strip() for p in self.source_provider_ids if str(p).strip()),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "snapshot_id": self.snapshot_id,
            "provider_id": self.provider_id,
            "created_at": self.created_at.value.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "content_hash": self.content_hash,
            "convention_count": self.convention_count,
            "source_provider_ids": list(self.source_provider_ids),
            "schema_version": self.schema_version,
            "notes": self.notes,
        }


class SnapshotConventionProvider(BaseConventionProvider):
    """Immutable, hash-verified snapshot of a versioned convention set."""

    def __init__(
        self,
        conventions: Iterable[ConventionSpec],
        *,
        snapshot_id: str,
        provider_id: str | None = None,
        created_at: datetime | UTCTimestamp | None = None,
        source_provider_ids: Iterable[str] = (),
        notes: str = "",
    ) -> None:
        super().__init__(provider_id or f"snapshot:{snapshot_id}")
        deduped: dict[tuple[str, str], ConventionSpec] = {}
        for item in conventions:
            spec = parse_convention_spec(item)
            key = (str(spec.convention_id), str(spec.version))
            if key in deduped:
                raise AdapterError(f"Duplicate convention {spec.reference} in snapshot")
            deduped[key] = spec

        ordered = tuple(deduped[k] for k in sorted(deduped))
        ts = (
            created_at
            if isinstance(created_at, UTCTimestamp)
            else UTCTimestamp(created_at or datetime.now(UTC))
        )
        self._specs = ordered
        self._manifest = ConventionSnapshotManifest(
            snapshot_id=snapshot_id,
            provider_id=self.provider_id,
            created_at=ts,
            content_hash=_sha256_for_specs(ordered),
            convention_count=len(ordered),
            source_provider_ids=tuple(source_provider_ids),
            notes=notes,
        )

    @property
    def manifest(self) -> ConventionSnapshotManifest:
        return self._manifest

    def verify_integrity(self) -> bool:
        """Recompute SHA-256 content hash and verify it matches ``manifest.content_hash``."""
        return _sha256_for_specs(self._specs) == self._manifest.content_hash

    @classmethod
    def from_provider(
        cls,
        provider: ConventionProvider,
        *,
        snapshot_id: str,
        created_at: datetime | UTCTimestamp | None = None,
        notes: str = "",
    ) -> SnapshotConventionProvider:
        """Capture an immutable point-in-time snapshot from any :class:`ConventionProvider`."""
        if not isinstance(provider, ConventionProvider):
            raise TypeError(f"Expected ConventionProvider, got {type(provider).__name__}")
        specs = provider.list_conventions()
        return cls(
            specs,
            snapshot_id=snapshot_id,
            created_at=created_at,
            source_provider_ids=(provider.provider_id,),
            notes=notes,
        )

    def to_json_dict(self) -> dict[str, Any]:
        return {
            "manifest": self._manifest.to_dict(),
            "conventions": [serialize_convention_spec(spec) for spec in self._specs],
        }

    def save_json(self, path: Path | str, *, indent: int = 2) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(self.to_json_dict(), indent=indent, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return target

    @classmethod
    def from_json_dict(
        cls,
        payload: Mapping[str, Any],
        *,
        verify_hash: bool = True,
    ) -> SnapshotConventionProvider:
        if not isinstance(payload, Mapping) or "manifest" not in payload or "conventions" not in payload:
            raise AdapterError("Snapshot JSON must contain 'manifest' and 'conventions' fields")
        m = payload["manifest"]
        raw_ts = str(m["created_at"])
        if raw_ts.endswith("Z"):
            raw_ts = raw_ts[:-1] + "+00:00"
        created_at = datetime.fromisoformat(raw_ts)
        specs = tuple(parse_convention_spec(rec) for rec in payload["conventions"])
        snap = cls(
            specs,
            snapshot_id=str(m["snapshot_id"]),
            provider_id=str(m.get("provider_id") or f"snapshot:{m['snapshot_id']}"),
            created_at=created_at,
            source_provider_ids=tuple(m.get("source_provider_ids", ())),
            notes=str(m.get("notes", "")),
        )
        expected_hash = str(m.get("content_hash", "")).lower()
        if verify_hash and expected_hash != snap.manifest.content_hash:
            raise AdapterError(
                f"Snapshot integrity check failed: expected {expected_hash!r}, "
                f"computed {snap.manifest.content_hash!r}"
            )
        return snap

    @classmethod
    def load_json(
        cls,
        path: Path | str,
        *,
        verify_hash: bool = True,
    ) -> SnapshotConventionProvider:
        src = Path(path)
        if not src.is_file():
            raise AdapterError(f"Snapshot file does not exist: {src}")
        try:
            payload = json.loads(src.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise AdapterError(f"Invalid snapshot JSON in {src}: {exc}") from exc
        return cls.from_json_dict(payload, verify_hash=verify_hash)

    def list_conventions(
        self,
        *,
        family: ConventionFamily | None = None,
    ) -> tuple[ConventionSpec, ...]:
        if family is None:
            return self._specs
        target = ConventionFamily(family)
        return tuple(spec for spec in self._specs if spec.family == target)
