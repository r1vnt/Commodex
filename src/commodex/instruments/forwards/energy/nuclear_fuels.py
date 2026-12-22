"""Nuclear fuel forwards: future delivery of eligible uranium and fuel-cycle materials.

Materials are commonly transferred by book transfer at a conversion or
enrichment facility rather than shipped. Eligibility is contractual: the
permitted origins and facilities, and for enriched material the agreed
U-235 assay range, are explicit terms checked by
:meth:`NuclearFuelForward.eligibility_problems`. Quantities may be stated as
compound mass (kg of U3O8 or UF6) or contained uranium; converting between
them uses a supplied uranium fraction, never a built-in constant.
Enrichment (separative work) and conversion are services, outside this
material forward.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import EnergyForward, QualityLimit, is_mass

__all__ = ["NuclearFuelForward", "NuclearMaterial", "NuclearQuantityBasis", "NuclearTransferMethod"]


class NuclearMaterial(StrEnum):
    URANIUM_CONCENTRATE = "uranium_concentrate"
    NATURAL_UF6 = "natural_uf6"
    ENRICHED_UF6 = "enriched_uf6"
    URANIUM_DIOXIDE = "uranium_dioxide"
    FABRICATED_FUEL = "fabricated_fuel"


_ENRICHED = frozenset({NuclearMaterial.ENRICHED_UF6, NuclearMaterial.URANIUM_DIOXIDE, NuclearMaterial.FABRICATED_FUEL})


class NuclearQuantityBasis(StrEnum):
    COMPOUND_MASS = "compound_mass"
    CONTAINED_URANIUM = "contained_uranium"


class NuclearTransferMethod(StrEnum):
    BOOK_TRANSFER = "book_transfer"
    PHYSICAL_DELIVERY = "physical_delivery"


@dataclass(frozen=True, slots=True, kw_only=True)
class NuclearFuelForward(EnergyForward):
    material: NuclearMaterial
    quantity_basis: NuclearQuantityBasis
    transfer_method: NuclearTransferMethod
    facility: str | None = None
    eligible_facilities: frozenset[str] | None = None
    eligible_origins: frozenset[str] | None = None
    excluded_origins: frozenset[str] = frozenset()
    assay_range: QualityLimit | None = None
    regulatory_references: tuple[str, ...] = ()

    def __post_init__(self):
        EnergyForward.__post_init__(self)
        object.__setattr__(self, "material", NuclearMaterial(self.material))
        object.__setattr__(self, "quantity_basis", NuclearQuantityBasis(self.quantity_basis))
        object.__setattr__(self, "transfer_method", NuclearTransferMethod(self.transfer_method))
        self.require_physical("Nuclear material delivery")
        if self.transfer_method is NuclearTransferMethod.BOOK_TRANSFER and not self.facility:
            raise ForwardValidationError("A book transfer names the facility holding the material")
        if self.facility is not None:
            _text(self.facility, "facility")
        for name in ("eligible_facilities", "eligible_origins"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, frozenset(getattr(self, name)))
        object.__setattr__(self, "excluded_origins", frozenset(self.excluded_origins))
        if self.eligible_origins is not None and self.eligible_origins & self.excluded_origins:
            raise ForwardValidationError("An origin cannot be both eligible and excluded")
        if self.facility and self.eligible_facilities is not None and self.facility not in self.eligible_facilities:
            raise ForwardValidationError("The transfer facility is not an eligible facility")
        if (self.material in _ENRICHED) != (self.assay_range is not None):
            raise ForwardValidationError("Enriched material (and only it) needs an agreed U-235 assay range")
        if self.assay_range is not None and not isinstance(self.assay_range, QualityLimit):
            raise ForwardValidationError("Expected an assay range as a quality limit")
        object.__setattr__(self, "regulatory_references",
                           tuple(_text(r, "regulatory reference") for r in self.regulatory_references))
        self.require_price_basis("kg")
        self.require_quantity_unit(is_mass, "a mass")

    def eligibility_problems(self, *, origin: str, facility: str | None = None,
                             assay=None) -> tuple[str, ...]:
        """Why supplied material is not contractually eligible; empty when it is."""
        problems = []
        if origin in self.excluded_origins:
            problems.append(f"origin {origin} is excluded")
        elif self.eligible_origins is not None and origin not in self.eligible_origins:
            problems.append(f"origin {origin} is not an eligible origin")
        where = facility or self.facility
        if self.eligible_facilities is not None and where not in self.eligible_facilities:
            problems.append(f"facility {where} is not eligible")
        if self.assay_range is not None:
            if assay is None:
                problems.append("no U-235 assay supplied")
            elif (breach := self.assay_range.breach(assay)) is not None:
                problems.append(breach)
        return tuple(problems)

    @staticmethod
    def contained_uranium(compound_mass: QuantityAmount, uranium_fraction) -> QuantityAmount:
        """Contained uranium in a compound mass, using the supplied uranium mass fraction."""
        fraction = _exact_decimal(uranium_fraction, "uranium fraction")
        if not Decimal(0) < fraction <= Decimal(1):
            raise ForwardValidationError("A uranium fraction lies between 0 and 1")
        return compound_mass.scaled(fraction)
