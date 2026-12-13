"""Convert lots to contracts without conflating settlement and physical measures."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType

from ....core.conventions.quantity import LotSizeRule
from .validation import positive, unit_name


@dataclass(frozen=True, slots=True)
class ContractSizeSpecification:
    lots_per_contract: Decimal = Decimal(1)
    delivery_unit: str | None = None
    settlement_unit: str | None = None
    display_unit: str | None = None
    measurement_unit: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "lots_per_contract", positive(self.lots_per_contract, "lots_per_contract"))
        for name in ("delivery_unit", "settlement_unit", "display_unit", "measurement_unit"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, unit_name(getattr(self, name)))

    def lots(self, contracts):
        return LotSizeRule(self.lots_per_contract, "lot", allow_fractional_lots=True).lots_to_quantity(contracts)


def calculate_contract_size(specification, *, contracts=1, measure="economic", **context):
    """Resolve positive economic size or convert to an explicitly declared measure."""
    definition = specification.contract_size
    if measure not in ("economic", "delivery", "settlement", "display", "measurement"):
        raise ValueError("Unknown measure")
    target = None if measure == "economic" else getattr(definition, measure + "_unit")
    if measure != "economic" and target is None:
        raise ValueError(f"Missing {measure} unit")
    lots = definition.lots(contracts)
    quantity = specification.lot_size.resolve(**context)
    if isinstance(quantity, Mapping):
        if target is not None:
            raise ValueError("Select a basket leg before converting units")
        return MappingProxyType({key: value * lots for key, value in quantity.items()})
    result = quantity * lots
    return result.to(target) if target else result
