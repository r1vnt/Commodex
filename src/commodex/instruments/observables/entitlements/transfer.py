"""Observed entitlement transfer records from external registries (Section 26)."""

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
    "EntitlementTransferObservation",
    "create_entitlement_transfer",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EntitlementTransferObservation:
    """Immutable externally confirmed registry transfer observation between accounts."""

    transfer_id: str
    entitlement_reference: str
    entitlement_kind: EntitlementKind | str
    registry_reference: str
    from_account_reference: str
    to_account_reference: str
    transferred_quantity: Decimal
    unit: str
    transferred_at: datetime
    transaction_reference: str | None = None
    scheme_reference: str | None = None
    serial_number_range: str | None = None
    settlement_reference: str | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "transfer_id", _text(self.transfer_id, "transfer_id"))
        object.__setattr__(self, "entitlement_reference", _text(self.entitlement_reference, "entitlement_reference"))
        object.__setattr__(
            self,
            "entitlement_kind",
            self.entitlement_kind
            if isinstance(self.entitlement_kind, EntitlementKind)
            else EntitlementKind(str(self.entitlement_kind).strip().lower()),
        )
        object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry_reference"))
        from_acc = _text(self.from_account_reference, "from_account_reference")
        to_acc = _text(self.to_account_reference, "to_account_reference")
        if from_acc == to_acc:
            raise ValueError("from_account_reference and to_account_reference must be distinct")
        object.__setattr__(self, "from_account_reference", from_acc)
        object.__setattr__(self, "to_account_reference", to_acc)
        object.__setattr__(self, "transferred_quantity", _positive_decimal(self.transferred_quantity, "transferred_quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "transferred_at", _req_utc(self.transferred_at, "transferred_at"))
        object.__setattr__(self, "transaction_reference", _opt_text(self.transaction_reference, "transaction_reference"))
        object.__setattr__(self, "scheme_reference", _opt_text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "serial_number_range", _opt_text(self.serial_number_range, "serial_number_range"))
        object.__setattr__(self, "settlement_reference", _opt_text(self.settlement_reference, "settlement_reference"))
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


def create_entitlement_transfer(
    transfer_id: str,
    *,
    entitlement_reference: str,
    entitlement_kind: EntitlementKind | str,
    registry_reference: str,
    from_account_reference: str,
    to_account_reference: str,
    transferred_quantity: Decimal | int | str,
    unit: str,
    transferred_at: datetime,
    **kwargs: Any,
) -> EntitlementTransferObservation:
    """Create an immutable :class:`EntitlementTransferObservation`."""
    return EntitlementTransferObservation(
        transfer_id=transfer_id,
        entitlement_reference=entitlement_reference,
        entitlement_kind=entitlement_kind,
        registry_reference=registry_reference,
        from_account_reference=from_account_reference,
        to_account_reference=to_account_reference,
        transferred_quantity=transferred_quantity,  # type: ignore[arg-type]
        unit=unit,
        transferred_at=transferred_at,
        **kwargs,
    )
