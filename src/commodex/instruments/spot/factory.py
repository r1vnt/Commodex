"""Construct validated spot definitions without generating identities or assuming spot dates."""

from datetime import date
from functools import partial
from types import MappingProxyType

from ..base.quantity import FixedQuantity
from ..base.types import InstrumentQuantity
from ..specifications.base import ProductSpecification
from .base import SpotInstrument
from .enums import DeliveryMechanism, SettlementMethod, SpotContractType
from .exceptions import SpotValidationError
from .protocols import SpotProductProtocol
from .references import CommodityReference, SpecificationReference
from .registry import SpotFamily, SpotRegistry
from .terms import QuantityTerms, SpotDeliveryTerms, SpotSettlementTerms


def _quantity_terms(quantity):
    if isinstance(quantity, FixedQuantity):
        fixed = quantity.resolve()
        quantity = InstrumentQuantity(quantity=fixed.amount, unit=fixed.unit, basis="fixed",
                                      commodity_id=fixed.commodity_id, parameters=fixed.metadata)
    if isinstance(quantity, InstrumentQuantity):
        return QuantityTerms(quantity=quantity.quantity, unit=quantity.unit, basis=quantity.basis,
                             quantity_definition=quantity)
    return quantity


def _terms(quantity, pricing, delivery, settlement):
    if isinstance(delivery, DeliveryMechanism):
        delivery = SpotDeliveryTerms(delivery_mechanism=delivery.value)
    if isinstance(settlement, SettlementMethod):
        settlement = SpotSettlementTerms(settlement_method=settlement.value)
    return dict(quantity_terms=_quantity_terms(quantity), pricing_terms=pricing,
                delivery_terms=delivery, settlement_terms=settlement)


_FAMILIES = MappingProxyType({family.family_id: family for family in (
    SpotFamily(family_id="crude_oil", sector="energy"),
    SpotFamily(family_id="natural_gas", sector="energy"),
    SpotFamily(family_id="lng", sector="energy"),
    SpotFamily(family_id="electricity", sector="energy"),
    SpotFamily(family_id="precious_metal", sector="precious_metals"),
    SpotFamily(family_id="metal_concentrate", sector="metals"),
    SpotFamily(family_id="grain", sector="agriculture"),
    SpotFamily(family_id="carbon_allowance", sector="environmental", contract_type="certificate"),
    SpotFamily(family_id="renewable_certificate", sector="environmental", contract_type="certificate"),
)})


def _specialised(name, /, **terms):
    return SpotFactory.create(family=_FAMILIES[name], **terms)


class SpotFactory:
    """Use create for individual terms or from_product for reusable market definitions.

    Specialised constructors default the commodity ID to the family name. Supply
    commodity= for an external canonical identity, such as a particular metal.
    """

    families = _FAMILIES

    @staticmethod
    def create(*, instrument_id: str, trade_date: date, specification: SpecificationReference | ProductSpecification | str,
               quantity: QuantityTerms | InstrumentQuantity | FixedQuantity, pricing, delivery, settlement,
               commodity: CommodityReference | str | None = None, family: SpotFamily | None = None,
               contract_type=None, sector=None, **terms) -> SpotInstrument:
        if isinstance(specification, ProductSpecification):
            if specification.instrument_type != "spot" or not specification.is_effective(trade_date):
                raise SpotValidationError("Expected an effective spot product specification")
            if terms.setdefault("product_id", specification.product_id) != specification.product_id:
                raise SpotValidationError("Product ID conflicts with specification")
            if commodity is None:
                commodity = specification.commodity_id
            elif getattr(commodity, "commodity_id", commodity) != specification.commodity_id:
                raise SpotValidationError("Commodity conflicts with specification")
            if sector is None:
                sector = specification.commodity_sector
            specification = specification.reference
        elif isinstance(specification, str):
            specification = SpecificationReference(specification_id=specification)
        if family is None:
            family = _FAMILIES.get(getattr(commodity, "commodity_id", commodity))
        if family is not None:
            if not isinstance(family, SpotFamily):
                raise SpotValidationError("Expected a SpotFamily")
            if commodity is None:
                commodity = family.family_id
            if sector is None:
                sector = family.sector
            if contract_type is None:
                contract_type = family.contract_type
        if commodity is None:
            raise SpotValidationError("Supply a commodity identity or family")
        if isinstance(commodity, str):
            commodity = CommodityReference(commodity_id=commodity)
        components = _terms(quantity, pricing, delivery, settlement)
        method = getattr(components["settlement_terms"], "settlement_method", None)
        if contract_type is None:
            contract_type = {
                SettlementMethod.REGISTRY_TRANSFER: SpotContractType.CERTIFICATE,
                SettlementMethod.WAREHOUSE_TRANSFER: SpotContractType.WAREHOUSE_RECEIPT,
            }.get(method, SpotContractType.PHYSICAL)
        if contract_type == SpotContractType.CERTIFICATE and method != SettlementMethod.REGISTRY_TRANSFER:
            raise SpotValidationError("Certificate products require registry transfer terms")
        return SpotInstrument(instrument_id=instrument_id, trade_date=trade_date, specification=specification,
                              commodity=commodity, contract_type=contract_type, sector=sector, **components, **terms)

    @staticmethod
    def from_product(product: SpotProductProtocol | str, *, instrument_id: str, trade_date: date,
                     quantity, pricing, delivery, settlement, registry: SpotRegistry | None = None,
                     namespace=None, product_version=None, **terms) -> SpotInstrument:
        """Resolve a product revision independently of the instrument and specification versions."""
        if isinstance(product, str):
            if registry is None:
                raise SpotValidationError("Supply a registry for a product ID")
            product = registry.get("product", product, namespace=namespace, version=product_version,
                                   effective_date=trade_date)
        elif product_version is not None or namespace is not None:
            raise SpotValidationError("Product selection requires a registered product ID")
        if not isinstance(product, SpotProductProtocol):
            raise SpotValidationError("Expected a spot product")
        return product.create_instrument(instrument_id=instrument_id, trade_date=trade_date,
                                         **_terms(quantity, pricing, delivery, settlement), **terms)

    crude_oil = staticmethod(partial(_specialised, "crude_oil"))
    natural_gas = staticmethod(partial(_specialised, "natural_gas"))
    lng = staticmethod(partial(_specialised, "lng"))
    electricity = staticmethod(partial(_specialised, "electricity"))
    precious_metal = staticmethod(partial(_specialised, "precious_metal"))
    metal_concentrate = staticmethod(partial(_specialised, "metal_concentrate"))
    grain = staticmethod(partial(_specialised, "grain"))
    carbon_allowance = staticmethod(partial(_specialised, "carbon_allowance"))
    renewable_certificate = staticmethod(partial(_specialised, "renewable_certificate"))
