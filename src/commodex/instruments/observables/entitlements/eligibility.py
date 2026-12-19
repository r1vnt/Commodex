"""Observed delivery, exchange, and scheme eligibility status for entitlements (Section 26)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from .types import (
    EligibilityOutcome,
    EntitlementKind,
    _freeze_meta,
    _opt_date,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "EntitlementEligibilityObservation",
    "create_eligibility_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EntitlementEligibilityObservation:
    """Immutable externally supplied eligibility assessment for an entitlement against a venue or scheme."""

    eligibility_id: str
    entitlement_reference: str
    entitlement_kind: EntitlementKind | str
    target_venue_or_scheme: str
    outcome: EligibilityOutcome | str
    valid_from: date | None = None
    valid_to: date | None = None
    contract_or_product_reference: str | None = None
    restriction_reason: str | None = None
    as_of_date: date | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "eligibility_id", _text(self.eligibility_id, "eligibility_id"))
        object.__setattr__(self, "entitlement_reference", _text(self.entitlement_reference, "entitlement_reference"))
        object.__setattr__(
            self,
            "entitlement_kind",
            self.entitlement_kind
            if isinstance(self.entitlement_kind, EntitlementKind)
            else EntitlementKind(str(self.entitlement_kind).strip().lower()),
        )
        object.__setattr__(self, "target_venue_or_scheme", _text(self.target_venue_or_scheme, "target_venue_or_scheme"))
        object.__setattr__(
            self,
            "outcome",
            self.outcome if isinstance(self.outcome, EligibilityOutcome) else EligibilityOutcome(str(self.outcome).strip().lower()),
        )
        vf = _opt_date(self.valid_from, "valid_from")
        vt = _opt_date(self.valid_to, "valid_to")
        if vf is not None and vt is not None and vt < vf:
            raise ValueError("valid_to cannot precede valid_from")
        object.__setattr__(self, "valid_from", vf)
        object.__setattr__(self, "valid_to", vt)
        object.__setattr__(self, "contract_or_product_reference", _opt_text(self.contract_or_product_reference, "contract_or_product_reference"))
        object.__setattr__(self, "restriction_reason", _opt_text(self.restriction_reason, "restriction_reason"))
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

    def is_eligible_on(self, check_date: date) -> bool:
        """Return True if reported ELIGIBLE and ``check_date`` falls within ``[valid_from, valid_to]``."""
        if type(check_date) is not date:
            raise TypeError("check_date must be an exact civil date")
        if self.outcome is not EligibilityOutcome.ELIGIBLE:
            return False
        if self.valid_from is not None and check_date < self.valid_from:
            return False
        if self.valid_to is not None and check_date > self.valid_to:
            return False
        return True


def create_eligibility_observation(
    eligibility_id: str,
    *,
    entitlement_reference: str,
    entitlement_kind: EntitlementKind | str,
    target_venue_or_scheme: str,
    outcome: EligibilityOutcome | str,
    **kwargs: Any,
) -> EntitlementEligibilityObservation:
    """Create an immutable :class:`EntitlementEligibilityObservation`."""
    return EntitlementEligibilityObservation(
        eligibility_id=eligibility_id,
        entitlement_reference=entitlement_reference,
        entitlement_kind=entitlement_kind,
        target_venue_or_scheme=target_venue_or_scheme,
        outcome=outcome,
        **kwargs,
    )
