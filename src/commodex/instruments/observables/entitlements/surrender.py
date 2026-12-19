"""Observed entitlement compliance surrender records (Section 26)."""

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
    "EntitlementSurrenderObservation",
    "create_entitlement_surrender",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EntitlementSurrenderObservation:
    """Immutable externally confirmed compliance surrender of an entitlement."""

    surrender_id: str
    entitlement_reference: str
    entitlement_kind: EntitlementKind | str
    registry_reference: str
    scheme_reference: str
    compliance_period: str
    surrendered_quantity: Decimal
    unit: str
    surrendered_at: datetime
    account_reference: str | None = None
    entity_reference: str | None = None
    transaction_reference: str | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "surrender_id", _text(self.surrender_id, "surrender_id"))
        object.__setattr__(self, "entitlement_reference", _text(self.entitlement_reference, "entitlement_reference"))
        object.__setattr__(
            self,
            "entitlement_kind",
            self.entitlement_kind
            if isinstance(self.entitlement_kind, EntitlementKind)
            else EntitlementKind(str(self.entitlement_kind).strip().lower()),
        )
        object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry_reference"))
        object.__setattr__(self, "scheme_reference", _text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "compliance_period", _text(self.compliance_period, "compliance_period"))
        object.__setattr__(self, "surrendered_quantity", _positive_decimal(self.surrendered_quantity, "surrendered_quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "surrendered_at", _req_utc(self.surrendered_at, "surrendered_at"))
        object.__setattr__(self, "account_reference", _opt_text(self.account_reference, "account_reference"))
        object.__setattr__(self, "entity_reference", _opt_text(self.entity_reference, "entity_reference"))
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


def create_entitlement_surrender(
    surrender_id: str,
    *,
    entitlement_reference: str,
    entitlement_kind: EntitlementKind | str,
    registry_reference: str,
    scheme_reference: str,
    compliance_period: str,
    surrendered_quantity: Decimal | int | str,
    unit: str,
    surrendered_at: datetime,
    **kwargs: Any,
) -> EntitlementSurrenderObservation:
    """Create an immutable :class:`EntitlementSurrenderObservation`."""
    return EntitlementSurrenderObservation(
        surrender_id=surrender_id,
        entitlement_reference=entitlement_reference,
        entitlement_kind=entitlement_kind,
        registry_reference=registry_reference,
        scheme_reference=scheme_reference,
        compliance_period=compliance_period,
        surrendered_quantity=surrendered_quantity,  # type: ignore[arg-type]
        unit=unit,
        surrendered_at=surrendered_at,
        **kwargs,
    )
