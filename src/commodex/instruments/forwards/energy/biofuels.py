"""Biofuel forwards: ethanol, biodiesel, renewable diesel, aviation fuel and feedstocks.

A sustainability premium is earned only on quantity covered by valid
certificates, so it is not folded into the unit price of the whole
delivery. :meth:`BiofuelForward.certified_quantity` matches supplied
certificates against the contract's scheme, minimum greenhouse-gas saving
and feedstock, reports every rejected certificate with its reason, and caps
the certified quantity at what was delivered.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ...cashflows.money import Money, _exact_decimal
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import EnergyForward, QualityLimit, check_quality, is_mass, is_volume

__all__ = [
    "BiofuelForward",
    "BiofuelProduct",
    "CertifiedQuantity",
    "SustainabilityCertificate",
    "SustainabilityPremium",
    "SustainabilityRequirement",
]


class BiofuelProduct(StrEnum):
    ETHANOL = "ethanol"
    BIODIESEL = "biodiesel"
    RENEWABLE_DIESEL = "renewable_diesel"
    SUSTAINABLE_AVIATION_FUEL = "sustainable_aviation_fuel"
    FEEDSTOCK = "feedstock"


@dataclass(frozen=True, slots=True, kw_only=True)
class SustainabilityRequirement:
    scheme: str
    minimum_ghg_saving: Decimal | None = None

    def __post_init__(self):
        object.__setattr__(self, "scheme", _text(self.scheme, "sustainability scheme"))
        if self.minimum_ghg_saving is not None:
            saving = _exact_decimal(self.minimum_ghg_saving, "minimum GHG saving")
            if not 0 <= saving <= 1:
                raise ForwardValidationError("A GHG saving is a fraction from 0 to 1")
            object.__setattr__(self, "minimum_ghg_saving", saving)


@dataclass(frozen=True, slots=True, kw_only=True)
class SustainabilityPremium:
    """A per-unit premium, in the contract quotation, paid on certified quantity under ``scheme``."""

    scheme: str
    amount: Decimal
    reference: str

    def __post_init__(self):
        object.__setattr__(self, "scheme", _text(self.scheme, "sustainability scheme"))
        object.__setattr__(self, "amount", _exact_decimal(self.amount, "premium"))
        object.__setattr__(self, "reference", _text(self.reference, "premium reference"))


@dataclass(frozen=True, slots=True, kw_only=True)
class SustainabilityCertificate:
    certificate_id: str
    scheme: str
    quantity: QuantityAmount
    feedstock: str | None = None
    ghg_saving: Decimal | None = None

    def __post_init__(self):
        object.__setattr__(self, "certificate_id", _text(self.certificate_id, "certificate"))
        object.__setattr__(self, "scheme", _text(self.scheme, "sustainability scheme"))
        if not isinstance(self.quantity, QuantityAmount) or self.quantity.magnitude <= 0:
            raise ForwardValidationError("A certificate covers a positive quantity")
        if self.ghg_saving is not None:
            object.__setattr__(self, "ghg_saving", _exact_decimal(self.ghg_saving, "GHG saving"))


@dataclass(frozen=True, slots=True)
class CertifiedQuantity:
    certified: QuantityAmount
    accepted: tuple[str, ...]
    rejected: dict[str, str]
    uncertified: QuantityAmount


@dataclass(frozen=True, slots=True, kw_only=True)
class BiofuelForward(EnergyForward):
    product: BiofuelProduct
    feedstock: str
    requirement: SustainabilityRequirement | None = None
    premium: SustainabilityPremium | None = None
    quality_limits: tuple[QualityLimit, ...] = ()

    def __post_init__(self):
        EnergyForward.__post_init__(self)
        object.__setattr__(self, "product", BiofuelProduct(self.product))
        object.__setattr__(self, "feedstock", _text(self.feedstock, "feedstock"))
        object.__setattr__(self, "quality_limits", tuple(self.quality_limits))
        if self.requirement is not None and not isinstance(self.requirement, SustainabilityRequirement):
            raise ForwardValidationError("Expected a sustainability requirement")
        if self.premium is not None:
            if not isinstance(self.premium, SustainabilityPremium):
                raise ForwardValidationError("Expected a sustainability premium")
            if self.requirement is None or self.premium.scheme != self.requirement.scheme:
                raise ForwardValidationError("A sustainability premium needs the matching scheme requirement")
        if any(not isinstance(limit, QualityLimit) for limit in self.quality_limits):
            raise ForwardValidationError("Expected quality limits")
        self.require_price_basis("bbl", "kg")
        self.require_quantity_unit(lambda u: is_volume(u) or is_mass(u), "a volume or mass")

    def check_quality(self, measurements):
        return check_quality(self.quality_limits, measurements)

    def _rejection(self, certificate: SustainabilityCertificate) -> str | None:
        req = self.requirement
        if certificate.scheme != req.scheme:
            return f"scheme {certificate.scheme} is not {req.scheme}"
        if certificate.feedstock is not None and certificate.feedstock != self.feedstock:
            return f"feedstock {certificate.feedstock} is not {self.feedstock}"
        if req.minimum_ghg_saving is not None:
            if certificate.ghg_saving is None:
                return "no GHG saving stated"
            if certificate.ghg_saving < req.minimum_ghg_saving:
                return f"GHG saving {certificate.ghg_saving} is below {req.minimum_ghg_saving}"
        return None

    def certified_quantity(self, certificates: Iterable[SustainabilityCertificate],
                           delivered: QuantityAmount) -> CertifiedQuantity:
        """Delivered quantity covered by valid certificates, never more than was delivered."""
        if self.requirement is None:
            raise ForwardValidationError("No sustainability requirement is agreed")
        accepted, rejected = [], {}
        covered = QuantityAmount.zero(delivered.unit)
        for certificate in certificates:
            if not isinstance(certificate, SustainabilityCertificate):
                raise ForwardValidationError("Expected sustainability certificates")
            if certificate.certificate_id in rejected or certificate.certificate_id in accepted:
                raise ForwardValidationError(f"Certificate {certificate.certificate_id} supplied twice")
            problem = self._rejection(certificate)
            if problem:
                rejected[certificate.certificate_id] = problem
                continue
            accepted.append(certificate.certificate_id)
            covered = covered + certificate.quantity.to(delivered.unit)
        certified = covered if covered.magnitude <= delivered.magnitude else delivered
        return CertifiedQuantity(certified, tuple(accepted), rejected, delivered - certified)

    def premium_amount(self, certificates: Iterable[SustainabilityCertificate], delivered: QuantityAmount) -> Money:
        """The sustainability premium on certified quantity only."""
        if self.premium is None:
            raise ForwardValidationError("No sustainability premium is agreed")
        certified = self.certified_quantity(certificates, delivered).certified
        terms = self.instrument.pricing_terms
        billed = certified.to(terms.quotation_unit.split("/", 1)[1])
        return Money(amount=billed.magnitude * self.premium.amount, currency=terms.currency)
