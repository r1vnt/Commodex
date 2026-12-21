"""Physical water supply. Access rights and extraction permits require separate instruments."""

from dataclasses import dataclass

from ....core.units import Q_
from ....core.units.assays.environmental.water import WaterAssay
from ..delivery.methods import TRANSFER_KINDS, resolve_delivery_method
from ..enums import DeliveryMechanism, QuantityBasis, SettlementMethod, SpotContractType
from ..exceptions import SpotValidationError
from .common import IndustrialSpot


@dataclass(frozen=True, slots=True, kw_only=True)
class WaterSpot(IndustrialSpot):
    mechanism: DeliveryMechanism
    assay: WaterAssay | None = None

    def __post_init__(self):
        IndustrialSpot.__post_init__(self)
        method = DeliveryMechanism(self.mechanism)
        object.__setattr__(self, "mechanism", method)
        if self.assay is not None and not isinstance(self.assay, WaterAssay):
            raise TypeError("Expected a physical water assay")
        if self.instrument.contract_type != SpotContractType.PHYSICAL or method in TRANSFER_KINDS or method in (
            DeliveryMechanism.SERVICE, DeliveryMechanism.GRID,
        ):
            raise SpotValidationError("Physical water requires a delivery mechanism for goods")
        resolve_delivery_method(self.instrument.delivery_terms.delivery_mechanism, method)
        settlement = self.instrument.settlement_terms
        for terms in (settlement, settlement.settlement_definition):
            if terms is None:
                continue
            if terms.settlement_method != SettlementMethod.PHYSICAL_DELIVERY:
                raise SpotValidationError("Water supply must settle by physical delivery")
            resolve_delivery_method(terms.delivery_mechanism, method)
        quantity = self.instrument.get_quantity_definition()
        if any(basis is not None and basis not in QuantityBasis._value2member_map_
               for basis in (quantity.basis, self.instrument.quantity_terms.basis)):
            raise SpotValidationError("Expected a physical water quantity basis")
        if not quantity.unit or not any(Q_(1, quantity.unit).is_compatible_with(u) for u in ("m^3", "kg")):
            raise SpotValidationError("Water supply quantity requires mass or volume")
        self.require_price_basis("m^3", "kg")

    def delivery_obligation(self, *, locations, mechanism=None, **terms):
        if mechanism is not None and mechanism != self.mechanism:
            raise SpotValidationError("Delivery differs from the water supply terms")
        return IndustrialSpot.delivery_obligation(self, locations=locations, mechanism=self.mechanism, **terms)
