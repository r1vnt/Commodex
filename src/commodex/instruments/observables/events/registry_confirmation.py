"""External environmental and entitlement registry confirmation observations (Section 27.1)."""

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
    _opt_text,
    _opt_utc,
    _positive_decimal,
    _req_utc,
)

__all__ = (
    "RegistryConfirmationObservation",
    "record_registry_confirmation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RegistryConfirmationObservation:
    """Immutable externally supplied confirmation of a registry transfer, issuance, retirement, or surrender."""

    confirmation_id: str
    registry_reference: str
    action_type: str
    transaction_reference: str
    confirmed_at: datetime
    outcome: ConfirmationOutcome | str = ConfirmationOutcome.CONFIRMED
    quantity: Decimal | None = None
    unit: str | None = None
    from_account_reference: str | None = None
    to_account_reference: str | None = None
    serial_number_range: str | None = None
    scheme_reference: str | None = None
    contract_reference: str | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "confirmation_id", _text(self.confirmation_id, "confirmation_id"))
        object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry_reference"))
        object.__setattr__(self, "action_type", _text(self.action_type, "action_type"))
        object.__setattr__(self, "transaction_reference", _text(self.transaction_reference, "transaction_reference"))
        object.__setattr__(self, "confirmed_at", _req_utc(self.confirmed_at, "confirmed_at"))
        object.__setattr__(
            self,
            "outcome",
            self.outcome if isinstance(self.outcome, ConfirmationOutcome) else ConfirmationOutcome(str(self.outcome).strip().lower()),
        )
        if self.quantity is not None:
            object.__setattr__(self, "quantity", _positive_decimal(self.quantity, "quantity"))
            object.__setattr__(self, "unit", _text(self.unit or "", "unit"))
        else:
            object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
        object.__setattr__(self, "from_account_reference", _opt_text(self.from_account_reference, "from_account_reference"))
        object.__setattr__(self, "to_account_reference", _opt_text(self.to_account_reference, "to_account_reference"))
        object.__setattr__(self, "serial_number_range", _opt_text(self.serial_number_range, "serial_number_range"))
        object.__setattr__(self, "scheme_reference", _opt_text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "contract_reference", _opt_text(self.contract_reference, "contract_reference"))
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


def record_registry_confirmation(
    confirmation_id: str,
    *,
    registry_reference: str,
    action_type: str,
    transaction_reference: str,
    confirmed_at: datetime,
    **kwargs: Any,
) -> RegistryConfirmationObservation:
    """Create an immutable :class:`RegistryConfirmationObservation`."""
    return RegistryConfirmationObservation(
        confirmation_id=confirmation_id,
        registry_reference=registry_reference,
        action_type=action_type,
        transaction_reference=transaction_reference,
        confirmed_at=confirmed_at,
        **kwargs,
    )
