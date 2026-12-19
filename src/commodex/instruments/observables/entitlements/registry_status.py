"""Externally supplied registry status observations for entitlements (Section 26)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    EntitlementKind,
    RegistryEntitlementStatus,
    _freeze_meta,
    _opt_text,
    _opt_utc,
    _req_utc,
)

__all__ = (
    "TRANSFERABLE_REGISTRY_STATUSES",
    "TERMINAL_REGISTRY_STATUSES",
    "RegistryStatusObservation",
    "create_registry_status_observation",
    "is_transferable_status",
)

TRANSFERABLE_REGISTRY_STATUSES: frozenset[RegistryEntitlementStatus] = frozenset(
    {
        RegistryEntitlementStatus.ACTIVE,
        RegistryEntitlementStatus.ISSUED,
        RegistryEntitlementStatus.ON_WARRANT,
    }
)

TERMINAL_REGISTRY_STATUSES: frozenset[RegistryEntitlementStatus] = frozenset(
    {
        RegistryEntitlementStatus.REDEEMED,
        RegistryEntitlementStatus.RETIRED,
        RegistryEntitlementStatus.SURRENDERED,
        RegistryEntitlementStatus.CANCELLED,
        RegistryEntitlementStatus.EXPIRED,
        RegistryEntitlementStatus.REVOKED,
    }
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RegistryStatusObservation:
    """Immutable externally supplied point-in-time registry status observation."""

    status_id: str
    entitlement_reference: str
    entitlement_kind: EntitlementKind | str
    registry_reference: str
    registry_status: RegistryEntitlementStatus | str
    observed_at: datetime
    previous_status: RegistryEntitlementStatus | str | None = None
    scheme_reference: str | None = None
    account_reference: str | None = None
    reason: str | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "status_id", _text(self.status_id, "status_id"))
        object.__setattr__(self, "entitlement_reference", _text(self.entitlement_reference, "entitlement_reference"))
        object.__setattr__(
            self,
            "entitlement_kind",
            self.entitlement_kind
            if isinstance(self.entitlement_kind, EntitlementKind)
            else EntitlementKind(str(self.entitlement_kind).strip().lower()),
        )
        object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry_reference"))
        object.__setattr__(
            self,
            "registry_status",
            self.registry_status
            if isinstance(self.registry_status, RegistryEntitlementStatus)
            else RegistryEntitlementStatus(str(self.registry_status).strip().lower()),
        )
        object.__setattr__(self, "observed_at", _req_utc(self.observed_at, "observed_at"))
        if self.previous_status is not None:
            object.__setattr__(
                self,
                "previous_status",
                self.previous_status
                if isinstance(self.previous_status, RegistryEntitlementStatus)
                else RegistryEntitlementStatus(str(self.previous_status).strip().lower()),
            )
        object.__setattr__(self, "scheme_reference", _opt_text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "account_reference", _opt_text(self.account_reference, "account_reference"))
        object.__setattr__(self, "reason", _opt_text(self.reason, "reason"))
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

    @property
    def is_terminal(self) -> bool:
        """True if the reported registry status is terminal (redeemed, retired, surrendered, cancelled, expired, revoked)."""
        return self.registry_status in TERMINAL_REGISTRY_STATUSES


def create_registry_status_observation(
    status_id: str,
    *,
    entitlement_reference: str,
    entitlement_kind: EntitlementKind | str,
    registry_reference: str,
    registry_status: RegistryEntitlementStatus | str,
    observed_at: datetime,
    **kwargs: Any,
) -> RegistryStatusObservation:
    """Create an immutable :class:`RegistryStatusObservation`."""
    return RegistryStatusObservation(
        status_id=status_id,
        entitlement_reference=entitlement_reference,
        entitlement_kind=entitlement_kind,
        registry_reference=registry_reference,
        registry_status=registry_status,
        observed_at=observed_at,
        **kwargs,
    )


def is_transferable_status(obs: RegistryStatusObservation | RegistryEntitlementStatus) -> bool:
    """Return True if the observed registry status permits transfer."""
    st = obs.registry_status if isinstance(obs, RegistryStatusObservation) else obs
    return st in TRANSFERABLE_REGISTRY_STATUSES
