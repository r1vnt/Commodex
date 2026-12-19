"""Observed entitlement permanent retirement records from registries (Section 26)."""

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
    "EntitlementRetirementObservation",
    "create_entitlement_retirement",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EntitlementRetirementObservation:
    """Immutable externally confirmed permanent retirement of an entitlement."""

    retirement_id: str
    entitlement_reference: str
    entitlement_kind: EntitlementKind | str
    registry_reference: str
    retired_quantity: Decimal
    unit: str
    retired_at: datetime
    account_reference: str | None = None
    beneficiary_reference: str | None = None
    scheme_reference: str | None = None
    serial_number_range: str | None = None
    claim_period_start: date | None = None
    claim_period_end: date | None = None
    retirement_reason: str | None = None
    is_irreversible: bool = True
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "retirement_id", _text(self.retirement_id, "retirement_id"))
        object.__setattr__(self, "entitlement_reference", _text(self.entitlement_reference, "entitlement_reference"))
        object.__setattr__(
            self,
            "entitlement_kind",
            self.entitlement_kind
            if isinstance(self.entitlement_kind, EntitlementKind)
            else EntitlementKind(str(self.entitlement_kind).strip().lower()),
        )
        object.__setattr__(self, "registry_reference", _text(self.registry_reference, "registry_reference"))
        object.__setattr__(self, "retired_quantity", _positive_decimal(self.retired_quantity, "retired_quantity"))
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "retired_at", _req_utc(self.retired_at, "retired_at"))
        object.__setattr__(self, "account_reference", _opt_text(self.account_reference, "account_reference"))
        object.__setattr__(self, "beneficiary_reference", _opt_text(self.beneficiary_reference, "beneficiary_reference"))
        object.__setattr__(self, "scheme_reference", _opt_text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "serial_number_range", _opt_text(self.serial_number_range, "serial_number_range"))
        cs = _opt_date(self.claim_period_start, "claim_period_start")
        ce = _opt_date(self.claim_period_end, "claim_period_end")
        if cs is not None and ce is not None and ce < cs:
            raise ValueError("claim_period_end cannot precede claim_period_start")
        object.__setattr__(self, "claim_period_start", cs)
        object.__setattr__(self, "claim_period_end", ce)
        object.__setattr__(self, "retirement_reason", _opt_text(self.retirement_reason, "retirement_reason"))
        if not isinstance(self.is_irreversible, bool):
            raise TypeError("is_irreversible must be a bool")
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


def create_entitlement_retirement(
    retirement_id: str,
    *,
    entitlement_reference: str,
    entitlement_kind: EntitlementKind | str,
    registry_reference: str,
    retired_quantity: Decimal | int | str,
    unit: str,
    retired_at: datetime,
    **kwargs: Any,
) -> EntitlementRetirementObservation:
    """Create an immutable :class:`EntitlementRetirementObservation`."""
    return EntitlementRetirementObservation(
        retirement_id=retirement_id,
        entitlement_reference=entitlement_reference,
        entitlement_kind=entitlement_kind,
        registry_reference=registry_reference,
        retired_quantity=retired_quantity,  # type: ignore[arg-type]
        unit=unit,
        retired_at=retired_at,
        **kwargs,
    )
