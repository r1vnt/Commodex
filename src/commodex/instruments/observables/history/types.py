"""Lightweight immutable types for in-memory or externally resolved historical views (Section 41.1)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import ObservationStatus

__all__ = (
    "HistoricalObservation",
    "VintageSnapshot",
)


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


def _opt_date(value: date | None, name: str) -> date | None:
    if value is None:
        return None
    if type(value) is not date:
        raise TypeError(f"{name} must be an exact civil date or None")
    return value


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
class HistoricalObservation:
    """Immutable historical observation record for point-in-time and vintage views."""

    observation_id: str
    observable_reference: str
    series_key: str
    value: Decimal | None
    unit: str | None = None
    currency: str | None = None
    reference_date: date | None = None
    observed_at: datetime | None = None
    published_at: datetime
    available_at: datetime | None = None
    revision_number: int = 0
    version: str | None = None
    status: ObservationStatus | str = ObservationStatus.FINAL
    supersedes_observation_id: str | None = None
    source_reference: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    fingerprint: str = ""

    def __post_init__(self) -> None:
        oid = _text(self.observation_id, "observation_id")
        oref = _text(self.observable_reference, "observable_reference")
        skey = _text(self.series_key, "series_key")
        val = _exact_decimal_opt(self.value, "value")
        unit = _opt_text(self.unit, "unit")
        ccy = _normalize_currency(self.currency, "currency")
        rdate = _opt_date(self.reference_date, "reference_date")
        obs_ts = _opt_utc(self.observed_at, "observed_at")
        pub_ts = _req_utc(self.published_at, "published_at")
        avail_ts = _opt_utc(self.available_at, "available_at")
        if isinstance(self.revision_number, bool) or not isinstance(self.revision_number, int) or self.revision_number < 0:
            raise ValueError("revision_number must be a non-negative integer")
        ver = _opt_text(self.version, "version")
        st = self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status))
        sup = _opt_text(self.supersedes_observation_id, "supersedes_observation_id")
        src = _opt_text(self.source_reference, "source_reference")
        meta = _freeze_meta(self.metadata)

        object.__setattr__(self, "observation_id", oid)
        object.__setattr__(self, "observable_reference", oref)
        object.__setattr__(self, "series_key", skey)
        object.__setattr__(self, "value", val)
        object.__setattr__(self, "unit", unit)
        object.__setattr__(self, "currency", ccy)
        object.__setattr__(self, "reference_date", rdate)
        object.__setattr__(self, "observed_at", obs_ts)
        object.__setattr__(self, "published_at", pub_ts)
        object.__setattr__(self, "available_at", avail_ts)
        object.__setattr__(self, "version", ver)
        object.__setattr__(self, "status", st)
        object.__setattr__(self, "supersedes_observation_id", sup)
        object.__setattr__(self, "source_reference", src)
        object.__setattr__(self, "metadata", meta)

        fp = _stable_fingerprint(
            {
                "observation_id": oid,
                "observable_reference": oref,
                "series_key": skey,
                "value": str(val) if val is not None else None,
                "unit": unit,
                "currency": ccy,
                "reference_date": rdate.isoformat() if rdate is not None else None,
                "observed_at": obs_ts.isoformat() if obs_ts is not None else None,
                "published_at": pub_ts.isoformat(),
                "available_at": avail_ts.isoformat() if avail_ts is not None else None,
                "revision_number": self.revision_number,
                "version": ver,
                "status": st.value,
                "supersedes_observation_id": sup,
                "source_reference": src,
            }
        )
        object.__setattr__(self, "fingerprint", fp)

    @property
    def knowledge_time(self) -> datetime:
        return self.available_at if self.available_at is not None else self.published_at

    @property
    def is_withdrawn(self) -> bool:
        return self.status is ObservationStatus.WITHDRAWN


@dataclass(frozen=True, slots=True, kw_only=True)
class VintageSnapshot:
    """Immutable view of a historical series as it appeared at a specific knowledge-time vintage."""

    observable_reference: str
    vintage_as_of: datetime
    observations: tuple[HistoricalObservation, ...]
    fingerprint: str = ""

    def __post_init__(self) -> None:
        oref = _text(self.observable_reference, "observable_reference")
        vts = _req_utc(self.vintage_as_of, "vintage_as_of")
        ordered = tuple(sorted(self.observations, key=lambda o: (o.series_key, o.revision_number, o.observation_id)))
        object.__setattr__(self, "observable_reference", oref)
        object.__setattr__(self, "vintage_as_of", vts)
        object.__setattr__(self, "observations", ordered)
        fp = _stable_fingerprint(
            {
                "observable_reference": oref,
                "vintage_as_of": vts.isoformat(),
                "observations": [o.fingerprint for o in ordered],
            }
        )
        object.__setattr__(self, "fingerprint", fp)
