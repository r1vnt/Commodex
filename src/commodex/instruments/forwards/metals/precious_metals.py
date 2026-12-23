"""Precious metal forwards: allocated bars, unallocated accounts and fine-weight settlement.

* **Account type.** Allocated metal is delivered as identified bars of an
  agreed bar specification; unallocated metal is a transfer between metal
  accounts and never names bars (:class:`BullionAccount`, reused from Spot).
* **Fine weight.** Quantities are fine metal. A bar's fine weight is its
  gross weight times its assayed fineness (:class:`BullionBar`), and the
  consideration is fine weight times the unit price.
* **Quotation.** Any currency, per any mass unit (troy ounce, gram,
  kilogram); an amount is always billed in the quotation's own unit.
* **Locations.** Several settlement locations may be eligible, each with a
  signed location differential (:class:`~.common.MetalDeliveryTerms`).
* **Financing.** A financing arrangement is recorded by reference only.
  Spot-forward swaps and metal leasing belong to the swaps and financing
  instrument families.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ....core.units.assays.metals.precious_metals import BullionAssay
from ...cashflows.money import Money, _exact_decimal
from ...specifications.identifiers import _text
from ...spot.metals.common import MetalMass
from ...spot.metals.precious_metals import BullionAccount, BullionBar
from ..commodity import fraction
from ..exceptions import ForwardValidationError, MissingForwardInputError
from ..quantities.fixed import QuantityAmount
from .common import MetalDeliveryTerms, MetalForward

__all__ = [
    "BarSpecification",
    "BullionAccount",
    "BullionAssay",
    "BullionBar",
    "MetalMass",
    "PreciousMetal",
    "PreciousMetalForward",
]


class PreciousMetal(StrEnum):
    GOLD = "Au"
    SILVER = "Ag"
    PLATINUM = "Pt"
    PALLADIUM = "Pd"
    RHODIUM = "Rh"
    IRIDIUM = "Ir"
    RUTHENIUM = "Ru"
    OSMIUM = "Os"


@dataclass(frozen=True, slots=True, kw_only=True)
class BarSpecification:
    """The bar type to be delivered, such as a 400 oz good-delivery gold bar."""

    bar_type: str
    minimum_fineness: Decimal
    minimum_gross: QuantityAmount | None = None
    maximum_gross: QuantityAmount | None = None
    approved_refiners: frozenset[str] | None = None

    def __post_init__(self):
        object.__setattr__(self, "bar_type", _text(self.bar_type, "bar type"))
        object.__setattr__(self, "minimum_fineness", fraction(self.minimum_fineness, "minimum fineness"))
        if self.approved_refiners is not None:
            object.__setattr__(self, "approved_refiners", frozenset(self.approved_refiners))

    def problems(self, bar: BullionBar, refiner: str | None = None) -> tuple[str, ...]:
        found = []
        if Decimal(str(bar.assay.fineness)) < self.minimum_fineness:
            found.append(f"bar {bar.bar_id} fineness is below {self.minimum_fineness}")
        gross = bar.gross_weight
        for limit, too in ((self.minimum_gross, "light"), (self.maximum_gross, "heavy")):
            if limit is None:
                continue
            weight = _exact_decimal(gross.quantity.to(limit.unit).magnitude, "bar weight")
            if (too == "light" and weight < limit.magnitude) or (too == "heavy" and weight > limit.magnitude):
                found.append(f"bar {bar.bar_id} is too {too} for {self.bar_type}")
        if self.approved_refiners is not None and refiner not in self.approved_refiners:
            found.append(f"bar {bar.bar_id} is not from an approved refiner")
        return tuple(found)


@dataclass(frozen=True, slots=True, kw_only=True)
class PreciousMetalForward(MetalForward):
    metal: PreciousMetal
    account_type: BullionAccount
    account_reference: str | None = None
    bar_specification: BarSpecification | None = None
    delivery: MetalDeliveryTerms | None = None
    financing_reference: str | None = None

    def __post_init__(self):
        MetalForward.__post_init__(self)
        object.__setattr__(self, "metal", PreciousMetal(self.metal))
        object.__setattr__(self, "account_type", BullionAccount(self.account_type))
        if self.account_type is BullionAccount.UNALLOCATED:
            if not self.account_reference:
                raise ForwardValidationError("An unallocated transfer names the metal account")
            if self.bar_specification is not None:
                raise ForwardValidationError("Unallocated metal is an account claim, not specified bars")
        elif self.physical and self.bar_specification is None:
            raise ForwardValidationError("Allocated delivery needs the agreed bar specification")
        if self.bar_specification is not None and not isinstance(self.bar_specification, BarSpecification):
            raise ForwardValidationError("Expected a bar specification")
        if self.delivery is not None and not isinstance(self.delivery, MetalDeliveryTerms):
            raise ForwardValidationError("Expected metal delivery terms")
        for name in ("account_reference", "financing_reference"):
            if getattr(self, name) is not None:
                _text(getattr(self, name), name)

    @property
    def quotation_currency(self) -> str:
        return self.instrument.pricing_terms.currency

    def check_bars(self, bars: Iterable[BullionBar], *, refiners=None) -> dict[str, tuple[str, ...]]:
        """Problems by bar id for an allocated delivery; empty when every bar qualifies."""
        if self.account_type is not BullionAccount.ALLOCATED:
            raise ForwardValidationError("Only allocated delivery names bars")
        refiners = dict(refiners or {})
        found = {}
        ids = set()
        for bar in bars:
            if not isinstance(bar, BullionBar):
                raise ForwardValidationError("Expected bullion bars")
            if bar.bar_id in ids:
                raise ForwardValidationError(f"Bar {bar.bar_id} delivered twice")
            ids.add(bar.bar_id)
            problems = list(self.bar_specification.problems(bar, refiners.get(bar.bar_id)))
            if bar.assay.primary_metal != self.metal.value:
                problems.append(f"bar {bar.bar_id} is not {self.metal.name.lower()}")
            if problems:
                found[bar.bar_id] = tuple(problems)
        return found

    def fine_weight(self, bars: Iterable[BullionBar], *, unit: str = "troy_ounce") -> QuantityAmount:
        bars = tuple(bars)
        if not bars:
            raise MissingForwardInputError("No bars for a fine-weight calculation")
        total = sum((_exact_decimal(bar.fine_weight(unit).magnitude, "fine weight") for bar in bars), Decimal(0))
        return QuantityAmount(total, unit)

    def consideration(self, fine_weight: QuantityAmount, unit_price, *, location: str | None = None) -> Money:
        """Fine weight times the unit price, plus any location differential, in the quotation currency."""
        price = _exact_decimal(unit_price, "unit price")
        if location is not None:
            if self.delivery is None:
                raise ForwardValidationError("No settlement locations are agreed")
            adjustment = self.delivery.location_adjustment(location)
            if adjustment is not None:
                price += adjustment.amount
        terms = self.instrument.pricing_terms
        billed = fine_weight.to(terms.quotation_unit.split("/", 1)[1])
        return Money(amount=billed.magnitude * price, currency=terms.currency)
