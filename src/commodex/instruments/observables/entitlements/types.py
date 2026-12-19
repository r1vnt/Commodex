"""Immutable shared types, vocabularies, and validation helpers for entitlement observables (Section 26).

Externally supplied registry records, statuses, and balances are represented here as observations.
Actual entitlement instrument definitions belong in ``instruments/entitlements/``, while
lifecycle state transitions belong in ``instruments/lifecycle/``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus

__all__ = (
    "EntitlementKind",
    "RegistryEntitlementStatus",
    "EligibilityOutcome",
    "EncumbranceKind",
    "CancellationReason",
    "EntitlementObservation",
)

_ZERO = Decimal("0")


class EntitlementKind(StrEnum):
    """Category of transferable commodity or environmental entitlement."""

    WAREHOUSE_WARRANT = "warehouse_warrant"
    WAREHOUSE_RECEIPT = "warehouse_receipt"
    SHIPPING_CERTIFICATE = "shipping_certificate"
    CARBON_ALLOWANCE = "carbon_allowance"
    CARBON_CREDIT = "carbon_credit"
    RENEWABLE_CERTIFICATE = "renewable_certificate"
    CAPACITY_ENTITLEMENT = "capacity_entitlement"
    STORAGE_ENTITLEMENT = "storage_entitlement"
    EMISSIONS_RIGHT = "emissions_right"
    CUSTOM = "custom"


class RegistryEntitlementStatus(StrEnum):
    """Externally reported registry status of an entitlement."""

    ACTIVE = "active"
    ISSUED = "issued"
    ON_WARRANT = "on_warrant"
    LOCKED = "locked"
    PLEDGED = "pledged"
    ENCUMBERED = "encumbered"
    PENDING_TRANSFER = "pending_transfer"
    TRANSFERRED = "transferred"
    CANCELLED_FOR_LOADOUT = "cancelled_for_loadout"
    REDEEMED = "redeemed"
    RETIRED = "retired"
    SURRENDERED = "surrendered"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    SUSPENDED = "suspended"
    REVOKED = "revoked"


class EligibilityOutcome(StrEnum):
    """Externally reported eligibility determination for delivery, trading, or compliance."""

    ELIGIBLE = "eligible"
    INELIGIBLE = "ineligible"
    CONDITIONALLY_ELIGIBLE = "conditionally_eligible"
    RESTRICTED = "restricted"
    EXPIRED = "expired"
    UNKNOWN = "unknown"


class EncumbranceKind(StrEnum):
    """Observed encumbrance or collateral restriction on an entitlement."""

    NONE = "none"
    PLEDGED = "pledged"
    MARGIN_COLLATERAL = "margin_collateral"
    LIEN = "lien"
    FROZEN = "frozen"
    DISPUTED = "disputed"


class CancellationReason(StrEnum):
    """Externally reported cause of an entitlement cancellation."""

    LOADOUT_OR_DELIVERY = "loadout_or_delivery"
    SPLIT_OR_CONSOLIDATION = "split_or_consolidation"
    REPLACEMENT = "replacement"
    ADMINISTRATIVE_ERROR = "administrative_error"
    EXPIRY = "expiry"
    VOLUNTARY_CANCELLATION = "voluntary_cancellation"
    REGULATORY_REVOCATION = "regulatory_revocation"
    OTHER = "other"


def _exact_decimal(value: Decimal | int | str, name: str) -> Decimal:
    if isinstance(value, bool):
        raise TypeError(f"{name} cannot be a bool")
    if isinstance(value, float):
        raise TypeError(f"{name} must be Decimal, int, or decimal string (not float)")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite():
        raise ValueError(f"{name} must be finite")
    return dec


def _non_negative_decimal(value: Decimal | int | str, name: str) -> Decimal:
    dec = _exact_decimal(value, name)
    if dec < _ZERO:
        raise ValueError(f"{name} cannot be negative (got {dec})")
    return dec


def _positive_decimal(value: Decimal | int | str, name: str) -> Decimal:
    dec = _exact_decimal(value, name)
    if dec <= _ZERO:
        raise ValueError(f"{name} must be strictly positive (got {dec})")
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


def _freeze_meta(meta: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not meta:
        return MappingProxyType({})
    return MappingProxyType(dict(sorted(meta.items())))


@dataclass(frozen=True, slots=True, kw_only=True)
class EntitlementObservation:
    """Common immutable base payload for externally supplied entitlement observations."""

    observation_id: str
    entitlement_reference: str
    entitlement_kind: EntitlementKind | str
    registry_reference: str
    scheme_reference: str | None = None
    account_reference: str | None = None
    quantity: Decimal | None = None
    unit: str | None = None
    registry_status: RegistryEntitlementStatus | str = RegistryEntitlementStatus.ACTIVE
    as_of_date: date | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "observation_id", _text(self.observation_id, "observation_id"))
        object.__setattr__(self, "entitlement_reference", _text(self.entitlement_reference, "entitlement_reference"))
        object.__setattr__(
            self,
            "entitlement_kind",
            self.entitlement_kind
            if isinstance(self.entitlement_kind, EntitlementKind)
            else EntitlementKind(str(self.entitlement_kind).strip().lower()),
        )
        object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry_reference"))
        object.__setattr__(self, "scheme_reference", _opt_text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "account_reference", _opt_text(self.account_reference, "account_reference"))
        if self.quantity is not None:
            object.__setattr__(self, "quantity", _non_negative_decimal(self.quantity, "quantity"))
            object.__setattr__(self, "unit", _text(self.unit or "", "unit"))
        else:
            object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(
            self,
            "registry_status",
            self.registry_status
            if isinstance(self.registry_status, RegistryEntitlementStatus)
            else RegistryEntitlementStatus(str(self.registry_status).strip().lower()),
        )
        object.__setattr__(self, "as_of_date", _opt_date(self.as_of_date, "as_of_date"))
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
