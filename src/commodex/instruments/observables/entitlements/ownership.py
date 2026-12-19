"""Observed entitlement ownership, custodian, and encumbrance records (Section 26)."""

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
    EncumbranceKind,
    EntitlementKind,
    _freeze_meta,
    _non_negative_decimal,
    _opt_date,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "EntitlementOwnershipObservation",
    "create_ownership_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EntitlementOwnershipObservation:
    """Immutable externally supplied registry ownership/holder observation (opaque party references)."""

    ownership_id: str
    entitlement_reference: str
    entitlement_kind: EntitlementKind | str
    registry_reference: str
    holder_reference: str
    account_reference: str
    beneficial_owner_reference: str | None = None
    custodian_reference: str | None = None
    encumbrance: EncumbranceKind | str = EncumbranceKind.NONE
    pledgee_reference: str | None = None
    quantity: Decimal | None = None
    unit: str | None = None
    as_of_date: date | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "ownership_id", _text(self.ownership_id, "ownership_id"))
        object.__setattr__(self, "entitlement_reference", _text(self.entitlement_reference, "entitlement_reference"))
        object.__setattr__(
            self,
            "entitlement_kind",
            self.entitlement_kind
            if isinstance(self.entitlement_kind, EntitlementKind)
            else EntitlementKind(str(self.entitlement_kind).strip().lower()),
        )
        object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry_reference"))
        object.__setattr__(self, "holder_reference", _text(self.holder_reference, "holder_reference"))
        object.__setattr__(self, "account_reference", _text(self.account_reference, "account_reference"))
        object.__setattr__(self, "beneficial_owner_reference", _opt_text(self.beneficial_owner_reference, "beneficial_owner_reference"))
        object.__setattr__(self, "custodian_reference", _opt_text(self.custodian_reference, "custodian_reference"))
        object.__setattr__(
            self,
            "encumbrance",
            self.encumbrance if isinstance(self.encumbrance, EncumbranceKind) else EncumbranceKind(str(self.encumbrance).strip().lower()),
        )
        object.__setattr__(self, "pledgee_reference", _opt_text(self.pledgee_reference, "pledgee_reference"))
        if self.quantity is not None:
            object.__setattr__(self, "quantity", _non_negative_decimal(self.quantity, "quantity"))
            object.__setattr__(self, "unit", _text(self.unit or "", "unit"))
        else:
            object.__setattr__(self, "unit", _opt_text(self.unit, "unit"))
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

    @property
    def is_unencumbered(self) -> bool:
        """True if no pledge, lien, freeze, or dispute is reported."""
        return self.encumbrance is EncumbranceKind.NONE


def create_ownership_observation(
    ownership_id: str,
    *,
    entitlement_reference: str,
    entitlement_kind: EntitlementKind | str,
    registry_reference: str,
    holder_reference: str,
    account_reference: str,
    **kwargs: Any,
) -> EntitlementOwnershipObservation:
    """Create an immutable :class:`EntitlementOwnershipObservation`."""
    return EntitlementOwnershipObservation(
        ownership_id=ownership_id,
        entitlement_reference=entitlement_reference,
        entitlement_kind=entitlement_kind,
        registry_reference=registry_reference,
        holder_reference=holder_reference,
        account_reference=account_reference,
        **kwargs,
    )
