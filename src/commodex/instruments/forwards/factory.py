"""Forward factory (section 26.1).

Constructs validated combinations of the shared terms; it never implements
forward logic of its own. :meth:`ForwardFactory.create` builds the
definition, the contract builders (``deliverable``, ``cash_settled``) bind
a direction and any financial settlement reference, and the sector
constructors wrap that contract in the existing sector class, passing the
sector's own terms straight through.

Conveniences accepted by every constructor:

* ``commodity`` and ``specification`` may be identifiers instead of references
  (a sector constructor defaults the commodity to its family identifier);
* ``quantity`` may be ``ForwardQuantityTerms``, a ``QuantityAmount`` or an
  ``(amount, unit)`` pair;
* ``settlement`` may be a settlement method name, settling in the pricing
  currency unless ``settlement_currency`` is given;
* ``delivery`` may be omitted for a forward without a delivery period.

Identifiers are never generated, except strip children, which are named
``{strip_id}-{start:%Y%m%d}`` after their delivery period.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import fields
from datetime import date
from functools import partial
from types import MappingProxyType

from ..specifications.base import ProductSpecification
from .agriculture.common import AgriculturalForward
from .base import ForwardInstrument, ForwardStrip
from .contracts import cash_settled as _cash_settled
from .contracts import deliverable as _deliverable
from .contracts.outright import ForwardContract
from .energy.crude_oil import CrudeOilForward
from .energy.electricity import ElectricityForward
from .energy.lng import LNGCargoForward
from .energy.natural_gas import NaturalGasForward
from .environmental.carbon_allowances import CarbonAllowanceForward
from .exceptions import (
    ForwardValidationError,
    InvalidForwardContractError,
    InvalidForwardQuantityError,
    InvalidForwardSettlementError,
    InvalidForwardStripError,
    UnsupportedForwardTypeError,
)
from .freight.forward_freight import FreightForward, freight_forward
from .metals.concentrates import ConcentrateForward
from .metals.precious_metals import PreciousMetalForward
from .pricing import average_price as _average_price
from .pricing import basis_price, fixed_price
from .quantities.fixed import QuantityAmount
from .references import CommodityReference, SpecificationReference
from .registry import ForwardEntryKind, ForwardFamily, ForwardRegistry
from .terms import ForwardDeliveryTerms, ForwardQuantityTerms, ForwardSettlementTerms

FAMILIES = MappingProxyType({family.family_id: family for family in (
    ForwardFamily(family_id="crude_oil", sector="energy", wrapper=CrudeOilForward),
    ForwardFamily(family_id="natural_gas", sector="energy", wrapper=NaturalGasForward),
    ForwardFamily(family_id="lng", sector="energy", wrapper=LNGCargoForward),
    ForwardFamily(family_id="electricity", sector="energy", wrapper=ElectricityForward),
    ForwardFamily(family_id="precious_metal", sector="precious_metals", wrapper=PreciousMetalForward),
    ForwardFamily(family_id="metal_concentrate", sector="metals", wrapper=ConcentrateForward),
    ForwardFamily(family_id="agricultural", sector="agriculture", wrapper=AgriculturalForward),
    ForwardFamily(family_id="carbon_allowance", sector="environmental", wrapper=CarbonAllowanceForward),
    ForwardFamily(family_id="freight", sector="freight", wrapper=FreightForward,
                  description="ForwardFactory.freight builds one settlement month with freight_forward"),
)})

_REGISTRY_SETTLEMENT = {"carbon_allowance"}

# Definition arguments recognised by type when a sector class has a field of the same name.
_DEFINITION_TYPES = {"delivery": (ForwardDeliveryTerms,), "settlement": (ForwardSettlementTerms, str)}


def _quantity(quantity) -> ForwardQuantityTerms:
    if isinstance(quantity, ForwardQuantityTerms):
        return quantity
    if isinstance(quantity, QuantityAmount):
        return ForwardQuantityTerms(quantity=quantity.magnitude, unit=quantity.unit)
    if isinstance(quantity, tuple) and len(quantity) == 2:
        return ForwardQuantityTerms(quantity=quantity[0], unit=quantity[1])
    raise InvalidForwardQuantityError("quantity must be quantity terms, a QuantityAmount or an (amount, unit) pair")


def _settlement(settlement, pricing, settlement_currency) -> ForwardSettlementTerms:
    if isinstance(settlement, ForwardSettlementTerms):
        if settlement_currency is not None and settlement.settlement_currency != settlement_currency:
            raise InvalidForwardSettlementError("settlement_currency conflicts with the settlement terms")
        return settlement
    if isinstance(settlement, str):
        return ForwardSettlementTerms(settlement_method=settlement,
                                      settlement_currency=settlement_currency or pricing.currency)
    raise InvalidForwardSettlementError("settlement must be settlement terms or a settlement method name")


class ForwardFactory:
    """Generic and specialised forward constructors over the shared terms."""

    families = FAMILIES

    @staticmethod
    def create(*, instrument_id: str, trade_date: date, commodity, specification, quantity, pricing,
               delivery: ForwardDeliveryTerms | None = None, settlement="physical",
               settlement_currency: str | None = None, market_convention=None, agreement=None,
               **terms) -> ForwardInstrument:
        """A validated forward definition from shared terms.

        ``market_convention`` (a convention or its id, e.g. ``"cleared"``)
        records that market's execution, clearing and documentation practice
        on the forward, with ``agreement`` as its master agreement.
        """
        if isinstance(specification, ProductSpecification):
            if terms.setdefault("product_id", specification.product_id) != specification.product_id:
                raise InvalidForwardContractError("Product ID conflicts with the specification")
            if commodity is None:
                commodity = specification.commodity_id
            elif getattr(commodity, "commodity_id", commodity) != specification.commodity_id:
                raise InvalidForwardContractError("Commodity conflicts with the specification")
            specification = specification.reference
        if isinstance(specification, str):
            specification = SpecificationReference(specification_id=specification)
        if isinstance(commodity, str):
            commodity = CommodityReference(commodity_id=commodity)
        if commodity is None:
            raise ForwardValidationError("Supply a commodity")
        instrument = ForwardInstrument(
            instrument_id=instrument_id, trade_date=trade_date, commodity=commodity, specification=specification,
            quantity_terms=_quantity(quantity), pricing_terms=pricing,
            delivery_terms=delivery if delivery is not None else ForwardDeliveryTerms(),
            settlement_terms=_settlement(settlement, pricing, settlement_currency), **terms)
        if market_convention is None:
            if agreement is not None:
                raise ForwardValidationError("A master agreement is recorded through a market convention")
            return instrument
        from .market_conventions import market_convention as _market_convention

        return _market_convention(market_convention).apply(instrument, agreement=agreement)

    # ------------------------------------------------------------------ contracts

    @staticmethod
    def deliverable(*, direction, contract_terms: dict | None = None, **definition) -> ForwardContract:
        """A physically (or registry-) settled forward."""
        definition.setdefault("settlement", "physical")
        return _deliverable(ForwardFactory.create(**definition), direction=direction, **(contract_terms or {}))

    @staticmethod
    def cash_settled(*, direction, reference, contract_terms: dict | None = None, **definition) -> ForwardContract:
        """A financially settled forward paying ``Q (reference - agreed price)`` to the long."""
        definition.setdefault("settlement", "cash")
        return _cash_settled(ForwardFactory.create(**definition), reference=reference, direction=direction,
                             **(contract_terms or {}))

    @staticmethod
    def average_price(*, fixings, direction, currency: str, quotation_unit: str, weights=None,
                      contract_price=None, **definition) -> ForwardContract:
        """An average-price forward.

        Cash-settled (when ``contract_price`` is given): pays the weighted
        average of ``fixings`` against the agreed price. Physical (no
        ``contract_price``): the purchase price itself is the average.
        """
        average = _average_price(tuple(fixings), weights=weights, currency=currency, quotation_unit=quotation_unit)
        if contract_price is None:
            return ForwardFactory.deliverable(direction=direction, pricing=average, **definition)
        agreed = fixed_price(contract_price, currency=currency, quotation_unit=quotation_unit)
        return ForwardFactory.cash_settled(direction=direction, reference=average, pricing=agreed, **definition)

    @staticmethod
    def basis(*, reference_a, reference_b, contract_basis, direction, currency: str, quotation_unit: str,
              **definition) -> ForwardContract:
        """A cash-settled basis forward paying ``Q[(I_A - I_B) - K_B]`` to the long."""
        spread = basis_price(reference_a, reference_b, currency=currency, quotation_unit=quotation_unit)
        agreed = fixed_price(contract_basis, currency=currency, quotation_unit=quotation_unit)
        return ForwardFactory.cash_settled(direction=direction, reference=spread, pricing=agreed, **definition)

    @staticmethod
    def strip(*, strip_id: str, periods: Iterable[tuple[date, date]], instrument_id: str | None = None,
              strip_terms: dict | None = None, **definition) -> ForwardStrip:
        """One child definition per delivery period, sharing every other term."""
        if instrument_id is not None:
            raise InvalidForwardStripError("Strip children are named from strip_id; do not pass instrument_id")
        delivery = definition.pop("delivery", None) or ForwardDeliveryTerms()
        children = []
        for start, end in periods:
            terms = {**{f.name: getattr(delivery, f.name) for f in fields(delivery)},
                     "delivery_start": start, "delivery_end": end}
            children.append(ForwardFactory.create(instrument_id=f"{strip_id}-{start:%Y%m%d}",
                                                  delivery=type(delivery)(**terms),
                                                  **{"maturity_date": end, **definition}))
        if not children:
            raise InvalidForwardStripError("A strip needs at least one delivery period")
        return ForwardStrip(strip_id=strip_id, forwards=tuple(children), **(strip_terms or {}))

    # ------------------------------------------------------------------ registry

    @staticmethod
    def from_product(product, *, registry: ForwardRegistry | None = None, namespace=None, product_version=None,
                     **terms) -> ForwardInstrument:
        """Build from a registered (or given) product, resolved on the trade date."""
        if isinstance(product, str):
            if registry is None:
                raise ForwardValidationError("Supply a registry to resolve a product identifier")
            product = registry.get(ForwardEntryKind.PRODUCT, product, namespace=namespace,
                                   version=product_version, effective_date=terms.get("trade_date"))
        elif product_version is not None or namespace is not None:
            raise ForwardValidationError("Product version and namespace need a registered product identifier")
        if not callable(getattr(product, "create_instrument", None)):
            raise ForwardValidationError("Expected a forward product")
        return product.create_instrument(**terms)

    @staticmethod
    def default_registry(*, namespace: str = "forwards") -> ForwardRegistry:
        """A registry pre-loaded with the built-in forward families."""
        from .market_conventions import MARKET_CONVENTIONS

        registry = ForwardRegistry(namespace=namespace)
        for family in FAMILIES.values():
            registry.register_family(family)
        for convention in MARKET_CONVENTIONS.values():
            registry.register_convention(convention.convention_id, convention, version=convention.version,
                                         aliases=(convention.convention_id.rsplit(".", 1)[-1],))
        return registry

    # ------------------------------------------------------------------ sectors

    @staticmethod
    def sector(family_id: str, *, direction, reference=None, contract_terms: dict | None = None, **arguments):
        """Wrap a deliverable (or, with ``reference``, cash-settled) contract in a family's sector class.

        Arguments naming the sector class's own fields go to it; the rest
        build the definition.
        """
        family = FAMILIES.get(family_id)
        if family is None or family.wrapper is None:
            raise UnsupportedForwardTypeError(f"No sector constructor for {family_id}")
        own = {f.name for f in fields(family.wrapper)} - {"contract"}
        # A sector field can share a name with a definition argument (a concentrate's
        # ``delivery`` is its metal delivery terms); definition terms go to the definition.
        sector_terms = {k: arguments.pop(k) for k in list(arguments)
                        if k in own and not isinstance(arguments[k], _DEFINITION_TYPES.get(k, ()))}
        arguments.setdefault("commodity", family_id)
        if reference is not None:
            contract = ForwardFactory.cash_settled(direction=direction, reference=reference,
                                                   contract_terms=contract_terms, **arguments)
        else:
            arguments.setdefault("settlement", "registry" if family_id in _REGISTRY_SETTLEMENT else "physical")
            contract = ForwardFactory.deliverable(direction=direction, contract_terms=contract_terms, **arguments)
        return family.wrapper(contract=contract, **sector_terms)

    crude_oil = staticmethod(partial(sector, "crude_oil"))
    natural_gas = staticmethod(partial(sector, "natural_gas"))
    lng = staticmethod(partial(sector, "lng"))
    electricity = staticmethod(partial(sector, "electricity"))
    precious_metal = staticmethod(partial(sector, "precious_metal"))
    metal_concentrate = staticmethod(partial(sector, "metal_concentrate"))
    agricultural = staticmethod(partial(sector, "agricultural"))
    carbon_allowance = staticmethod(partial(sector, "carbon_allowance"))
    freight = staticmethod(freight_forward)


__all__ = ["FAMILIES", "ForwardFactory"]
