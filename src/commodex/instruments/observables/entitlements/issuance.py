"""Observed entitlement issuance records from external registries (Section 26)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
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
    _positive_decimal,
    _req_utc,
)

__all__ = (
    "EntitlementIssuanceObservation",
    "create_entitlement_issuance",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EntitlementIssuanceObservation:
    """Immutable externally confirmed registry issuance event observation."""

    issuance_id: str
    entitlement_reference: str
    entitlement_kind: EntitlementKind | str
    registry_reference: str
    issued_quantity: Decimal
    unit: str
    issued_at: datetime
    issuer_reference: str | None = None
    recipient_account_reference: str | None = None
    scheme_reference: str | None = None
    serial_number_range: str | None = None
    vintage_year: int | None = None
    expiry_date: date | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "issuance_id", _text(self.issuance_id, "issuance_id"))
        object.__setattr__(self, "entitlement_reference", _text(self.entitlement_reference, "entitlement_reference"))
        object.__setattr__(
            self,
            "entitlement_kind",
            self.entitlement_kind
            if isinstance(self.entitlement_kind, EntitlementKind)
            else EntitlementKind(str(self.entitlement_kind).strip().lower()),
        )
        object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry_reference"))
        object.__setattr__(self, "issued_quantity", _positive_decimal(self.issued_quantity, "issued_quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "issued_at", _req_utc(self.issued_at, "issued_at"))
        object.__setattr__(self, "issuer_reference", _opt_text(self.issuer_reference, "issuer_reference"))
        object.__setattr__(self, "recipient_account_reference", _opt_text(self.recipient_account_reference, "recipient_account_reference"))
        object.__setattr__(self, "scheme_reference", _opt_text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "serial_number_range", _opt_text(self.serial_number_range, "serial_number_range"))
        if self.vintage_year is not None:
            if isinstance(self.vintage_year, bool) or not isinstance(self.vintage_year, int) or self.vintage_year < 1990:
                raise ValueError("vintage_year must be a valid calendar year integer")
        object.__setattr__(self, "expiry_date", _opt_date(self.expiry_date, "expiry_date"))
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


def create_entitlement_issuance(
    issuance_id: str,
    *,
    entitlement_reference: str,
    entitlement_kind: EntitlementKind | str,
    registry_reference: str,
    issued_quantity: Decimal | int | str,
    unit: str,
    issued_at: datetime,
    **kwargs: Any,
) -> EntitlementIssuanceObservation:
    """Create an immutable :class:`EntitlementIssuanceObservation`."""
    return EntitlementIssuanceObservation(
        issuance_id=issuance_id,
        entitlement_reference=entitlement_reference,
        entitlement_kind=entitlement_kind,
        registry_reference=registry_reference,
        issued_quantity=issued_quantity,  # type: ignore[arg-type]
        unit=unit,
        issued_at=issued_at,
        **kwargs,
    )
