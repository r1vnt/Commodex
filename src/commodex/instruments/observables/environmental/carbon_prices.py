"""Carbon allowance, carbon credit, and environmental certificate price observations (Section 25.1)."""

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
    _exact_decimal,
    _freeze_meta,
    _normalize_currency,
    _opt_date,
    _opt_text,
    _opt_utc,
)

__all__ = (
    "CarbonPriceObservation",
    "create_carbon_price_observation",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class CarbonPriceObservation:
    """Immutable externally supplied carbon allowance, credit, or certificate price observation."""

    price_id: str
    scheme_reference: str
    price: Decimal
    currency: str
    quotation_unit: str = "tCO2e"
    instrument_reference: str | None = None
    vintage_year: int | None = None
    compliance_period: str | None = None
    price_type: str = "settlement"
    registry_reference: str | None = None
    as_of_date: date | None = None
    observed_at: datetime | None = None
    published_at: datetime | None = None
    source_reference: str | None = None
    origin: ObservationOrigin | str = ObservationOrigin.OBSERVED
    status: ObservationStatus | str = ObservationStatus.FINAL
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "price_id", _text(self.price_id, "price_id"))
        object.__setattr__(self, "scheme_reference", _text(self.scheme_reference, "scheme_reference"))
        object.__setattr__(self, "price", _exact_decimal(self.price, "price"))
        object.__setattr__(self, "currency", _normalize_currency(self.currency, "currency"))
        object.__setattr__(self, "quotation_unit", _text(self.quotation_unit, "quotation_unit"))
        object.__setattr__(self, "instrument_reference", _opt_text(self.instrument_reference, "instrument_reference"))
        if self.vintage_year is not None:
            if isinstance(self.vintage_year, bool) or not isinstance(self.vintage_year, int) or self.vintage_year < 1990:
                raise ValueError("vintage_year must be a valid calendar year integer")
        object.__setattr__(self, "compliance_period", _opt_text(self.compliance_period, "compliance_period"))
        object.__setattr__(self, "price_type", _text(self.price_type, "price_type"))
        object.__setattr__(self, "registry_reference", _opt_text(self.registry_reference, "registry_reference"))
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


def create_carbon_price_observation(
    price_id: str,
    *,
    scheme_reference: str,
    price: Decimal | int | str,
    currency: str,
    quotation_unit: str = "tCO2e",
    **kwargs: Any,
) -> CarbonPriceObservation:
    """Create an immutable :class:`CarbonPriceObservation`."""
    return CarbonPriceObservation(
        price_id=price_id,
        scheme_reference=scheme_reference,
        price=price,  # type: ignore[arg-type]
        currency=currency,
        quotation_unit=quotation_unit,
        **kwargs,
    )
