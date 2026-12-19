"""Observed entitlement physical redemption / load-out records (Section 26)."""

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
    EntitlementKind,
    _freeze_meta,
    _opt_text,
    _opt_utc,
    _positive_decimal,
    _req_utc,
)

__all__ = (
    "EntitlementRedemptionObservation",
    "create_entitlement_redemption",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EntitlementRedemptionObservation:
    """Immutable externally confirmed physical redemption or load-out of an entitlement."""

    redemption_id: str
    entitlement_reference: str
    entitlement_kind: EntitlementKind | str
    registry_reference: str
    redeemed_quantity: Decimal
    unit: str
    redeemed_at: datetime
    holder_reference: str | None = None
    delivery_location_reference: str | None = None
    warehouse_or_facility_reference: str | None = None
    release_order_reference: str | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "redemption_id", _text(self.redemption_id, "redemption_id"))
        object.__setattr__(self, "entitlement_reference", _text(self.entitlement_reference, "entitlement_reference"))
        object.__setattr__(
            self,
            "entitlement_kind",
            self.entitlement_kind
            if isinstance(self.entitlement_kind, EntitlementKind)
            else EntitlementKind(str(self.entitlement_kind).strip().lower()),
        )
        object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry_reference"))
        object.__setattr__(self, "redeemed_quantity", _positive_decimal(self.redeemed_quantity, "redeemed_quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "redeemed_at", _req_utc(self.redeemed_at, "redeemed_at"))
        object.__setattr__(self, "holder_reference", _opt_text(self.holder_reference, "holder_reference"))
        object.__setattr__(self, "delivery_location_reference", _opt_text(self.delivery_location_reference, "delivery_location_reference"))
        object.__setattr__(self, "warehouse_or_facility_reference", _opt_text(self.warehouse_or_facility_reference, "warehouse_or_facility_reference"))
        object.__setattr__(self, "release_order_reference", _opt_text(self.release_order_reference, "release_order_reference"))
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


def create_entitlement_redemption(
    redemption_id: str,
    *,
    entitlement_reference: str,
    entitlement_kind: EntitlementKind | str,
    registry_reference: str,
    redeemed_quantity: Decimal | int | str,
    unit: str,
    redeemed_at: datetime,
    **kwargs: Any,
) -> EntitlementRedemptionObservation:
    """Create an immutable :class:`EntitlementRedemptionObservation`."""
    return EntitlementRedemptionObservation(
        redemption_id=redemption_id,
        entitlement_reference=entitlement_reference,
        entitlement_kind=entitlement_kind,
        registry_reference=registry_reference,
        redeemed_quantity=redeemed_quantity,  # type: ignore[arg-type]
        unit=unit,
        redeemed_at=redeemed_at,
        **kwargs,
    )
