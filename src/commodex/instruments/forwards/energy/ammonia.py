"""Ammonia forwards: conventional and low-emissions supply.

A low-emissions forward must name the specification it is measured against,
and may carry an emissions-intensity limit (for example kg CO2e per tonne).
A missing intensity is reported as missing, never treated as compliant.
"""

from __future__ import annotations

from dataclasses import dataclass

from ...specifications.identifiers import _text
from ...spot.energy.ammonia import AmmoniaType
from ..delivery.cargo import CargoTerms
from ..exceptions import ForwardValidationError
from .common import EnergyForward, QualityLimit, check_quality, is_mass

__all__ = ["AmmoniaForward", "AmmoniaType"]


@dataclass(frozen=True, slots=True, kw_only=True)
class AmmoniaForward(EnergyForward):
    ammonia_type: AmmoniaType
    emissions_reference: str | None = None
    emissions_limit: QualityLimit | None = None
    certification_reference: str | None = None
    quality_limits: tuple[QualityLimit, ...] = ()
    cargo: CargoTerms | None = None

    def __post_init__(self):
        EnergyForward.__post_init__(self)
        object.__setattr__(self, "ammonia_type", AmmoniaType(self.ammonia_type))
        object.__setattr__(self, "quality_limits", tuple(self.quality_limits))
        low = self.ammonia_type is AmmoniaType.LOW_EMISSIONS
        if low and not self.emissions_reference:
            raise ForwardValidationError("Low-emissions ammonia must name its emissions specification")
        if self.emissions_limit is not None:
            if not isinstance(self.emissions_limit, QualityLimit) or self.emissions_limit.maximum is None:
                raise ForwardValidationError("An emissions limit is a quality limit with a maximum")
            if not low:
                raise ForwardValidationError("An emissions limit applies to low-emissions ammonia")
        for name in ("emissions_reference", "certification_reference"):
            if getattr(self, name) is not None:
                _text(getattr(self, name), name)
        if any(not isinstance(limit, QualityLimit) for limit in self.quality_limits):
            raise ForwardValidationError("Expected quality limits")
        if self.cargo is not None:
            self.require_physical("Ammonia cargo terms")
            if not isinstance(self.cargo, CargoTerms) or self.cargo.instrument_id != self.instrument.instrument_id:
                raise ForwardValidationError("Expected this forward's cargo terms")
        self.require_price_basis("kg")
        self.require_quantity_unit(is_mass, "a mass")

    def check_quality(self, measurements):
        """Quality limits plus, for low-emissions supply, the emissions-intensity limit."""
        limits = (*self.quality_limits, *((self.emissions_limit,) if self.emissions_limit else ()))
        return check_quality(limits, measurements)
