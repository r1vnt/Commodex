"""Observed vintage, compliance-period, banking, and expiry attributes for entitlements (Section 26)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    EntitlementKind,
    _freeze_meta,
    _opt_date,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "EntitlementVintageObservation",
    "create_vintage_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EntitlementVintageObservation:
    """Immutable externally supplied vintage and expiry metadata observation for an entitlement."""

    vintage_id: str
    entitlement_reference: str
    entitlement_kind: EntitlementKind | str
    vintage_year: int
    production_start_date: date | None = None
    production_end_date: date | None = None
    expiry_date: date | None = None
    compliance_period: str | None = None
    scheme_reference: str | None = None
    is_bankable: bool | None = None
    is_borrowable: bool | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "vintage_id", _text(self.vintage_id, "vintage_id"))
        object.__setattr__(self, "entitlement_reference", _text(self.entitlement_reference, "entitlement_reference"))
        object.__setattr__(
            self,
            "entitlement_kind",
            self.entitlement_kind
            if isinstance(self.entitlement_kind, EntitlementKind)
            else EntitlementKind(str(self.entitlement_kind).strip().lower()),
        )
        if isinstance(self.vintage_year, bool) or not isinstance(self.vintage_year, int) or self.vintage_year < 1990:
            raise ValueError("vintage_year must be a valid calendar year integer")
        ps = _opt_date(self.production_start_date, "production_start_date")
        pe = _opt_date(self.production_end_date, "production_end_date")
        exp = _opt_date(self.expiry_date, "expiry_date")
        if ps is not None and pe is not None and pe < ps:
            raise ValueError("production_end_date cannot precede production_start_date")
        if pe is not None and exp is not None and exp < pe:
            raise ValueError("expiry_date cannot precede production_end_date")
        object.__setattr__(self, "production_start_date", ps)
        object.__setattr__(self, "production_end_date", pe)
        object.__setattr__(self, "expiry_date", exp)
        object.__setattr__(self, "compliance_period", _opt_text(self.compliance_period, "compliance_period"))
        object.__setattr__(self, "scheme_reference", _opt_text(self.scheme_reference, "scheme_reference"))
        if self.is_bankable is not None and not isinstance(self.is_bankable, bool):
            raise TypeError("is_bankable must be a bool or None")
        if self.is_borrowable is not None and not isinstance(self.is_borrowable, bool):
            raise TypeError("is_borrowable must be a bool or None")
        object.__setattr__(self, "observed_at", _opt_utc(self.observed_at, "observed_at"))
        object.__setattr__(self, "published_at", _opt_utc(self.published_at, "published_at"))
        object.__setattr__(self, "source_reference", _opt_text(self.source_reference, "source_reference"))
        object.__setattr__(
            self,
            "origin",
            self.origin if isinstance(self.origin, ObservationOrigin) else ObservationOrigin(str(self.origin)),
        )
        object.__setattr__(
            self,
            "status",
            self.status if isinstance(self.status, ObservationStatus) else ObservationStatus(str(self.status)),
        )
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))

    def is_expired_on(self, check_date: date) -> bool:
        """Return True if ``expiry_date`` is set and ``check_date > expiry_date``."""
        if type(check_date) is not date:
            raise TypeError("check_date must be an exact civil date")
        return self.expiry_date is not None and check_date > self.expiry_date


def create_vintage_observation(
    vintage_id: str,
    *,
    entitlement_reference: str,
    entitlement_kind: EntitlementKind | str,
    vintage_year: int,
    **kwargs: Any,
) -> EntitlementVintageObservation:
    """Create an immutable :class:`EntitlementVintageObservation`."""
    return EntitlementVintageObservation(
        vintage_id=vintage_id,
        entitlement_reference=entitlement_reference,
        entitlement_kind=entitlement_kind,
        vintage_year=vintage_year,
        **kwargs,
    )
