"""Verified carbon dioxide removal (CDR) observations (Section 25.1)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin, ObservationStatus
from ..types import ObservationWindow
from .types import (
    GwpBasis,
    RemovalMethod,
    VerificationStatus,
    _freeze_meta,
    _non_negative_decimal,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "CarbonRemovalObservation",
    "create_carbon_removal_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CarbonRemovalObservation:
    """Immutable externally supplied carbon removal record (DAC, BECCS, biochar, weathering, etc.)."""

    removal_id: str
    project_id: str
    removal_method: RemovalMethod | str
    gross_removed_quantity: Decimal
    net_removed_quantity: Decimal
    unit: str = "tCO2"
    measurement_methodology: str
    gwp_basis: GwpBasis | str = GwpBasis.IPCC_AR6_100Y
    durability_years: int | None = None
    buffer_pool_fraction: Decimal | None = None
    monitoring_period: ObservationWindow | None = None
    scheme_reference: str | None = None
    registry_reference: str | None = None
    verifier_reference: str | None = None
    verification_status: VerificationStatus | str = VerificationStatus.UNVERIFIED
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "removal_id", _text(self.removal_id, "removal_id"))
        object.__setattr__(self, "project_id", _text(self.project_id, "project_id"))
        object.__setattr__(
            self,
            "removal_method",
            self.removal_method
            if isinstance(self.removal_method, RemovalMethod)
            else RemovalMethod(str(self.removal_method).strip().lower()),
        )
        gross = _non_negative_decimal(self.gross_removed_quantity, "gross_removed_quantity")
        net = _non_negative_decimal(self.net_removed_quantity, "net_removed_quantity")
        if net > gross:
            raise ValueError(f"net_removed_quantity ({net}) cannot exceed gross_removed_quantity ({gross})")
        object.__setattr__(self, "gross_removed_quantity", gross)
        object.__setattr__(self, "net_removed_quantity", net)
        object.__setattr__(self, "unit", _text(self.unit, "unit"))
        object.__setattr__(self, "measurement_methodology", _text(self.measurement_methodology, "measurement_methodology"))
        object.__setattr__(
            self,
            "gwp_basis",
            self.gwp_basis if isinstance(self.gwp_basis, GwpBasis) else GwpBasis(str(self.gwp_basis).strip().lower()),
        )
        if self.durability_years is not None:
            if isinstance(self.durability_years, bool) or not isinstance(self.durability_years, int) or self.durability_years <= 0:
                raise ValueError("durability_years must be a positive integer")
        if self.buffer_pool_fraction is not None:
            buf = _non_negative_decimal(self.buffer_pool_fraction, "buffer_pool_fraction")
            if buf > Decimal("1"):
                raise ValueError("buffer_pool_fraction must be in [0, 1]")
            object.__setattr__(self, "buffer_pool_fraction", buf)
        if self.monitoring_period is not None and not isinstance(self.monitoring_period, ObservationWindow):
            raise TypeError("monitoring_period must be an ObservationWindow or None")
        object.__setattr__(self, "scheme_reference", _opt_text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "registry_reference", _opt_text(self.registry_reference, "registry_reference"))
        object.__setattr__(self, "verifier_reference", _opt_text(self.verifier_reference, "verifier_reference"))
        object.__setattr__(
            self,
            "verification_status",
            self.verification_status
            if isinstance(self.verification_status, VerificationStatus)
            else VerificationStatus(str(self.verification_status).strip().lower()),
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


def create_carbon_removal_observation(
    removal_id: str,
    *,
    project_id: str,
    removal_method: RemovalMethod | str,
    gross_removed_quantity: Decimal | int | str,
    net_removed_quantity: Decimal | int | str,
    measurement_methodology: str,
    **kwargs: Any,
) -> CarbonRemovalObservation:
    """Create an immutable :class:`CarbonRemovalObservation`."""
    return CarbonRemovalObservation(
        removal_id=removal_id,
        project_id=project_id,
        removal_method=removal_method,
        gross_removed_quantity=gross_removed_quantity,  # type: ignore[arg-type]
        net_removed_quantity=net_removed_quantity,  # type: ignore[arg-type]
        measurement_methodology=measurement_methodology,
        **kwargs,
    )
