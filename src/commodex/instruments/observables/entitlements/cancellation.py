"""Observed entitlement cancellation records (e.g. warrant cancellation for load-out) (Section 26)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    CancellationReason,
    EntitlementKind,
    _freeze_meta,
    _opt_text,
    _opt_utc,
    _positive_decimal,
    _req_utc,
)

__all__ = (
    "EntitlementCancellationObservation",
    "create_entitlement_cancellation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EntitlementCancellationObservation:
    """Immutable externally confirmed cancellation of an entitlement in a registry."""

    cancellation_id: str
    entitlement_reference: str
    entitlement_kind: EntitlementKind | str
    registry_reference: str
    cancelled_quantity: Decimal
    unit: str
    cancelled_at: datetime
    reason: CancellationReason | str = CancellationReason.LOADOUT_OR_DELIVERY
    account_reference: str | None = None
    replacement_entitlement_references: tuple[str, ...] = ()
    transaction_reference: str | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "cancellation_id", _text(self.cancellation_id, "cancellation_id"))
        object.__setattr__(self, "entitlement_reference", _text(self.entitlement_reference, "entitlement_reference"))
        object.__setattr__(
            self,
            "entitlement_kind",
            self.entitlement_kind
            if isinstance(self.entitlement_kind, EntitlementKind)
            else EntitlementKind(str(self.entitlement_kind).strip().lower()),
        )
        object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry_reference"))
        object.__setattr__(self, "cancelled_quantity", _positive_decimal(self.cancelled_quantity, "cancelled_quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "cancelled_at", _req_utc(self.cancelled_at, "cancelled_at"))
        object.__setattr__(
            self,
            "reason",
            self.reason if isinstance(self.reason, CancellationReason) else CancellationReason(str(self.reason).strip().lower()),
        )
        object.__setattr__(self, "account_reference", _opt_text(self.account_reference, "account_reference"))
        object.__setattr__(
            self,
            "replacement_entitlement_references",
            tuple(_text(r, "replacement_entitlement_reference") for r in self.replacement_entitlement_references),
        )
        object.__setattr__(self, "transaction_reference", _opt_text(self.transaction_reference, "transaction_reference"))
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


def create_entitlement_cancellation(
    cancellation_id: str,
    *,
    entitlement_reference: str,
    entitlement_kind: EntitlementKind | str,
    registry_reference: str,
    cancelled_quantity: Decimal | int | str,
    unit: str,
    cancelled_at: datetime,
    **kwargs: Any,
) -> EntitlementCancellationObservation:
    """Create an immutable :class:`EntitlementCancellationObservation`."""
    return EntitlementCancellationObservation(
        cancellation_id=cancellation_id,
        entitlement_reference=entitlement_reference,
        entitlement_kind=entitlement_kind,
        registry_reference=registry_reference,
        cancelled_quantity=cancelled_quantity,  # type: ignore[arg-type]
        unit=unit,
        cancelled_at=cancelled_at,
        **kwargs,
    )
