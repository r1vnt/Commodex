"""Renewable certificate forwards: future renewable energy certificate transfers.

Guarantees of origin, RECs, I-RECs and similar certificates each represent
one unit of energy (normally 1 MWh) produced by an eligible technology in a
production period. The contract may restrict technology, production country
and the production window; these are read from the batch's ``technology``
and ``country`` attributes and its production period. A production-linked
contract (a renewable PPA's certificates) follows supplied generation.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ...observables.environmental.types import CertificateKind
from ..commodity import is_energy, references
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import CertificateBatch, EnvironmentalForward

__all__ = ["CertificateKind", "RenewableCertificateForward"]


@dataclass(frozen=True, slots=True, kw_only=True)
class RenewableCertificateForward(EnvironmentalForward):
    certificate_kind: CertificateKind
    technologies: tuple[str, ...] = ()
    countries: tuple[str, ...] = ()
    production_start: date | None = None
    production_end: date | None = None

    def __post_init__(self):
        EnvironmentalForward.__post_init__(self)
        object.__setattr__(self, "certificate_kind", CertificateKind(self.certificate_kind))
        object.__setattr__(self, "technologies", references(self.technologies, "technology"))
        object.__setattr__(self, "countries", references(self.countries, "country"))
        if (self.production_start is None) != (self.production_end is None):
            raise ForwardValidationError("Give both ends of the production window")
        if self.production_start is not None and self.production_end < self.production_start:
            raise ForwardValidationError("The production window cannot end before it starts")
        self.require_quantity_unit(is_energy, "an energy quantity (one certificate per unit of energy)")

    def certificates_for(self, generation: QuantityAmount) -> QuantityAmount:
        """Whole certificates for ``generation`` in the contract unit (fractions are not issued)."""
        amount = generation.to(self.committed.unit).exact
        return QuantityAmount(amount.numerator // amount.denominator, self.committed.unit)

    def extra_problems(self, batch: CertificateBatch) -> list[str]:
        found = []
        technology, country = batch.attributes.get("technology"), batch.attributes.get("country")
        if self.technologies and technology not in self.technologies:
            found.append(f"technology {technology} is not eligible")
        if self.countries and country not in self.countries:
            found.append(f"production country {country} is not eligible")
        if self.production_start is not None:
            if batch.produced_from is None or batch.produced_to is None:
                found.append("the production period is not stated")
            elif batch.produced_from < self.production_start or batch.produced_to > self.production_end:
                found.append(f"produced {batch.produced_from} to {batch.produced_to}, outside the production window")
        return found
