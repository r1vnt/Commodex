"""Core immutable provenance types and vocabularies (Section 40.1)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text

__all__ = (
    "VerificationStatus",
    "ProviderCategory",
    "ObservationProvenance",
)


class VerificationStatus(StrEnum):
    """Independent verification status of an observation record."""

    UNVERIFIED = "unverified"
    SELF_REPORTED = "self_reported"
    PROVIDER_CONFIRMED = "provider_confirmed"
    INDEPENDENTLY_VERIFIED = "independently_verified"
    AUDITED = "audited"
    DISPUTED = "disputed"
    FAILED = "failed"


class ProviderCategory(StrEnum):
    """Category of an external or internal observation provider."""

    EXCHANGE = "exchange"
    CLEARING_HOUSE = "clearing_house"
    PRICE_REPORTING_AGENCY = "price_reporting_agency"
    BENCHMARK_ADMINISTRATOR = "benchmark_administrator"
    SYSTEM_OPERATOR = "system_operator"
    METERING_AGENT = "metering_agent"
    WEATHER_AGENCY = "weather_agency"
    INSPECTION_LABORATORY = "inspection_laboratory"
    REGISTRY = "registry"
    INTERNAL_CALCULATION = "internal_calculation"
    CUSTOM = "custom"


def _opt_text(value: str | None, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _req_utc(value: datetime | UTCTimestamp, name: str) -> datetime:
    if isinstance(value, UTCTimestamp):
        return value.value
    if isinstance(value, datetime):
        return UTCTimestamp(value).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


def _opt_utc(value: datetime | UTCTimestamp | None, name: str) -> datetime | None:
    if value is None:
        return None
    return _req_utc(value, name)


def _exact_decimal_opt(value: Decimal | int | str | None, name: str) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


def _normalize_currency(code: str | None, name: str = "currency") -> str | None:
    if code is None:
        return None
    txt = _text(code, name).upper()
    if len(txt) != 3 or not txt.isalpha():
        raise ValueError(f"{name} must be a 3-letter ISO currency code (got {code!r})")
    return txt


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


def _stable_fingerprint(payload: Mapping[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationProvenance:
    """Comprehensive immutable provenance record for an observation (Section 40.1)."""

    provider_id: str
    source_reference: str
    source_observation_id: str | None = None
    methodology_reference: str | None = None
    methodology_version: str | None = None
    publication_timestamp: datetime | None = None
    retrieval_timestamp: datetime | None = None
    source_version: str | None = None
    observation_revision: int = 0
    input_references: tuple[str, ...] = ()
    transformation_references: tuple[str, ...] = ()
    verification_status: VerificationStatus | str = VerificationStatus.UNVERIFIED
    licence_reference: str | None = None
    implementation_version: str | None = None
    knowledge_time_cutoff: datetime | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    fingerprint: str = ""

    def __post_init__(self) -> None:
        pid = _text(self.provider_id, "provider_id")
        sref = _text(self.source_reference, "source_reference")
        soid = _opt_text(self.source_observation_id, "source_observation_id")
        mref = _opt_text(self.methodology_reference, "methodology_reference")
        mver = _opt_text(self.methodology_version, "methodology_version")
        pub = _opt_utc(self.publication_timestamp, "publication_timestamp")
        ret = _opt_utc(self.retrieval_timestamp, "retrieval_timestamp")
        sver = _opt_text(self.source_version, "source_version")
        if isinstance(self.observation_revision, bool) or not isinstance(self.observation_revision, int) or self.observation_revision < 0:
            raise ValueError("observation_revision must be a non-negative integer")
        inputs = tuple(_text(r, "input_reference") for r in self.input_references)
        trans = tuple(_text(t, "transformation_reference") for t in self.transformation_references)
        ver = (
            self.verification_status
            if isinstance(self.verification_status, VerificationStatus)
            else VerificationStatus(str(self.verification_status))
        )
        lic = _opt_text(self.licence_reference, "licence_reference")
        impl = _opt_text(self.implementation_version, "implementation_version")
        cutoff = _opt_utc(self.knowledge_time_cutoff, "knowledge_time_cutoff")
        meta = _freeze_meta(self.metadata)

        object.__setattr__(self, "provider_id", pid)
        object.__setattr__(self, "source_reference", sref)
        object.__setattr__(self, "source_observation_id", soid)
        object.__setattr__(self, "methodology_reference", mref)
        object.__setattr__(self, "methodology_version", mver)
        object.__setattr__(self, "publication_timestamp", pub)
        object.__setattr__(self, "retrieval_timestamp", ret)
        object.__setattr__(self, "source_version", sver)
        object.__setattr__(self, "input_references", inputs)
        object.__setattr__(self, "transformation_references", trans)
        object.__setattr__(self, "verification_status", ver)
        object.__setattr__(self, "licence_reference", lic)
        object.__setattr__(self, "implementation_version", impl)
        object.__setattr__(self, "knowledge_time_cutoff", cutoff)
        object.__setattr__(self, "metadata", meta)

        fp = _stable_fingerprint(
            {
                "provider_id": pid,
                "source_reference": sref,
                "source_observation_id": soid,
                "methodology_reference": mref,
                "methodology_version": mver,
                "publication_timestamp": pub.isoformat() if pub is not None else None,
                "retrieval_timestamp": ret.isoformat() if ret is not None else None,
                "source_version": sver,
                "observation_revision": self.observation_revision,
                "input_references": list(inputs),
                "transformation_references": list(trans),
                "verification_status": ver.value,
                "licence_reference": lic,
                "implementation_version": impl,
                "knowledge_time_cutoff": cutoff.isoformat() if cutoff is not None else None,
            }
        )
        object.__setattr__(self, "fingerprint", fp)
