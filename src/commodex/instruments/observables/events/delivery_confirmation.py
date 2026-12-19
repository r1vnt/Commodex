"""External physical delivery confirmation observations (Section 27.1).

Confirming that physical delivery occurred is an observation; discharging the
corresponding delivery obligation is a Lifecycle operation.
"""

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
    ConfirmationOutcome,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
    _req_utc,
)

__all__ = (
    "DeliveryConfirmationObservation",
    "record_delivery_confirmation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryConfirmationObservation:
    """Immutable externally supplied confirmation that physical commodity delivery occurred."""

    confirmation_id: str
    delivery_reference: str
    commodity: str
    delivered_quantity: Decimal
    unit: str
    confirmed_at: datetime
    outcome: ConfirmationOutcome | str = ConfirmationOutcome.CONFIRMED
    completed_at: datetime | None = None
    location_reference: str | None = None
    contract_reference: str | None = None
    inspector_or_terminal_reference: str | None = None
    document_reference: str | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "confirmation_id", _text(self.confirmation_id, "confirmation_id"))
        object.__setattr__(self, "delivery_reference", _text(self.delivery_reference, "delivery_reference"))
        object.__setattr__(self, "commodity", _text(self.commodity, "commodity"))
        object.__setattr__(self, "delivered_quantity", _non_negative_decimal(self.delivered_quantity, "delivered_quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "confirmed_at", _req_utc(self.confirmed_at, "confirmed_at"))
        object.__setattr__(
            self,
            "outcome",
            self.outcome if isinstance(self.outcome, ConfirmationOutcome) else ConfirmationOutcome(str(self.outcome).strip().lower()),
        )
        object.__setattr__(self, "completed_at", _opt_utc(self.completed_at, "completed_at"))
        object.__setattr__(self, "location_reference", _opt_text(self.location_reference, "location_reference"))
        object.__setattr__(self, "contract_reference", _opt_text(self.contract_reference, "contract_reference"))
        object.__setattr__(
            self,
            "inspector_or_terminal_reference",
            _opt_text(self.inspector_or_terminal_reference, "inspector_or_terminal_reference"),
        )
        object.__setattr__(self, "document_reference", _opt_text(self.document_reference, "document_reference"))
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


def record_delivery_confirmation(
    confirmation_id: str,
    *,
    delivery_reference: str,
    commodity: str,
    delivered_quantity: Decimal | int | str,
    unit: str,
    confirmed_at: datetime,
    **kwargs: Any,
) -> DeliveryConfirmationObservation:
    """Create an immutable :class:`DeliveryConfirmationObservation`."""
    return DeliveryConfirmationObservation(
        confirmation_id=confirmation_id,
        delivery_reference=delivery_reference,
        commodity=commodity,
        delivered_quantity=delivered_quantity,  # type: ignore[arg-type]
        unit=unit,
        confirmed_at=confirmed_at,
        **kwargs,
    )
