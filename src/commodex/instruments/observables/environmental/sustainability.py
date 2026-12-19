"""Physical commodity sustainability certification and eligibility observations (Section 25.1)."""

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
    ChainOfCustodyModel,
    SustainabilityStatus,
    VerificationStatus,
    _exact_decimal,
    _freeze_meta,
    _opt_date,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "SustainabilityObservation",
    "create_sustainability_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SustainabilityObservation:
    """Immutable externally supplied physical commodity sustainability certification record."""

    sustainability_id: str
    commodity: str
    scheme_reference: str
    sustainability_status: SustainabilityStatus | str
    chain_of_custody: ChainOfCustodyModel | str = ChainOfCustodyModel.MASS_BALANCE
    certificate_reference: str | None = None
    proof_of_sustainability_reference: str | None = None
    feedstock_or_origin: str | None = None
    ghg_savings_pct: Decimal | None = None
    lifecycle_emissions_value: Decimal | None = None
    lifecycle_emissions_unit: str | None = None
    valid_from: date | None = None
    valid_to: date | None = None
    certification_body_reference: str | None = None
    verification_status: VerificationStatus | str = VerificationStatus.VERIFIED
    batch_or_shipment_reference: str | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "sustainability_id", _text(self.sustainability_id, "sustainability_id"))
        object.__setattr__(self, "commodity", _text(self.commodity, "commodity"))
        object.__setattr__(self, "scheme_reference", _text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(
            self,
            "sustainability_status",
            self.sustainability_status
            if isinstance(self.sustainability_status, SustainabilityStatus)
            else SustainabilityStatus(str(self.sustainability_status).strip().lower()),
        )
        object.__setattr__(
            self,
            "chain_of_custody",
            self.chain_of_custody
            if isinstance(self.chain_of_custody, ChainOfCustodyModel)
            else ChainOfCustodyModel(str(self.chain_of_custody).strip().lower()),
        )
        object.__setattr__(self, "certificate_reference", _opt_text(self.certificate_reference, "certificate_reference"))
        object.__setattr__(
            self,
            "proof_of_sustainability_reference",
            _opt_text(self.proof_of_sustainability_reference, "proof_of_sustainability_reference"),
        )
        object.__setattr__(self, "feedstock_or_origin", _opt_text(self.feedstock_or_origin, "feedstock_or_origin"))
        if self.ghg_savings_pct is not None:
            pct = _exact_decimal(self.ghg_savings_pct, "ghg_savings_pct")
            if pct > Decimal("100"):
                raise ValueError(f"ghg_savings_pct cannot exceed 100 (got {pct})")
            object.__setattr__(self, "ghg_savings_pct", pct)
        if self.lifecycle_emissions_value is not None:
            object.__setattr__(
                self,
                "lifecycle_emissions_value",
                _exact_decimal(self.lifecycle_emissions_value, "lifecycle_emissions_value"),
            )
            object.__setattr__(
                self,
                "lifecycle_emissions_unit",
                _text(self.lifecycle_emissions_unit or "", "lifecycle_emissions_unit"),
            )
        else:
            object.__setattr__(
                self,
                "lifecycle_emissions_unit",
                _opt_text(self.lifecycle_emissions_unit, "lifecycle_emissions_unit"),
            )
        vf = _opt_date(self.valid_from, "valid_from")
        vt = _opt_date(self.valid_to, "valid_to")
        if vf is not None and vt is not None and vt < vf:
            raise ValueError("valid_to cannot precede valid_from")
        object.__setattr__(self, "valid_from", vf)
        object.__setattr__(self, "valid_to", vt)
        object.__setattr__(
            self,
            "certification_body_reference",
            _opt_text(self.certification_body_reference, "certification_body_reference"),
        )
        object.__setattr__(
            self,
            "verification_status",
            self.verification_status
            if isinstance(self.verification_status, VerificationStatus)
            else VerificationStatus(str(self.verification_status).strip().lower()),
        )
        object.__setattr__(
            self,
            "batch_or_shipment_reference",
            _opt_text(self.batch_or_shipment_reference, "batch_or_shipment_reference"),
        )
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

    def is_valid_on(self, check_date: date) -> bool:
        """Return True if certified and valid on ``check_date``."""
        if type(check_date) is not date:
            raise TypeError("check_date must be an exact civil date")
        if self.sustainability_status is not SustainabilityStatus.CERTIFIED:
            return False
        if self.valid_from is not None and check_date < self.valid_from:
            return False
        if self.valid_to is not None and check_date > self.valid_to:
            return False
        return True


def create_sustainability_observation(
    sustainability_id: str,
    *,
    commodity: str,
    scheme_reference: str,
    sustainability_status: SustainabilityStatus | str,
    **kwargs: Any,
) -> SustainabilityObservation:
    """Create an immutable :class:`SustainabilityObservation`."""
    return SustainabilityObservation(
        sustainability_id=sustainability_id,
        commodity=commodity,
        scheme_reference=scheme_reference,
        sustainability_status=sustainability_status,
        **kwargs,
    )
