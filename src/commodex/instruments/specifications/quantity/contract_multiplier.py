"""Resolve exactly one per-contract exposure before applying price changes."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType

from ....core.conventions.quantity import ContractMultiplierRule
from .contract_size import calculate_contract_size
from .enums import MultiplierType
from .validation import number, positive
from .variable_quantity import VariableQuantity


@dataclass(frozen=True, slots=True)
class ContractMultiplierSpecification:
    """A supplied value replaces economic size unless includes_contract_size=False.

    Percentage values are percentage points. Formula inputs are evaluated
    externally. Rate-duration and basket multipliers derive from the lot.
    """

    kind: MultiplierType
    value: Decimal | None = None
    includes_contract_size: bool = True
    formula: VariableQuantity | None = None

    def __post_init__(self):
        object.__setattr__(self, "kind", MultiplierType(self.kind))
        if type(self.includes_contract_size) is not bool:
            raise TypeError("includes_contract_size must be boolean")
        if self.kind == MultiplierType.FORMULA:
            if not isinstance(self.formula, VariableQuantity) or self.value is not None:
                raise ValueError("Supply a formula input only")
        elif self.formula is not None:
            raise ValueError("Unexpected formula input")
        elif self.kind in (MultiplierType.RATE_DURATION, MultiplierType.BASKET):
            if self.value is not None or not self.includes_contract_size:
                raise ValueError("The contract quantity supplies this multiplier")
        else:
            object.__setattr__(self, "value", positive(self.value, "multiplier"))

    def factor(self, inputs):
        if self.formula is not None:
            return self.formula.resolve(inputs)
        if self.kind == MultiplierType.PERCENTAGE:
            return self.value / 100
        return self.value


def resolve_contract_multiplier(specification, *, inputs=None, quantity_unit=None, **context):
    """Return a scalar or a mapping of component IDs to per-contract amounts."""
    rule = specification.multiplier
    factor = rule.factor(inputs) if rule else None
    if factor is not None and rule.includes_contract_size:
        if quantity_unit is not None:
            raise ValueError("An inclusive multiplier is already in quoted units")
        return factor
    quantity = calculate_contract_size(specification, inputs=inputs, **context)
    factor = Decimal(1) if factor is None else factor
    if isinstance(quantity, Mapping):
        if quantity_unit is not None:
            raise ValueError("Use the separate basket component units")
        return MappingProxyType({k: Decimal(str(v.magnitude)) * factor for k, v in quantity.items()})
    if quantity_unit is not None:
        quantity = quantity.to(quantity_unit)
    return Decimal(str(quantity.magnitude)) * factor


def _linear(multiplier, contracts, price):
    if multiplier == 0:
        return Decimal(0)
    return ContractMultiplierRule(multiplier).notional_value(contracts, price)


def calculate_value_change(specification, price_change, *, contracts=1, **context):
    """Signed linear change. Basket movements must be expressed in one currency."""
    multiplier = resolve_contract_multiplier(specification, **context)
    contracts = number(contracts, "contracts")
    if isinstance(multiplier, Mapping):
        if not isinstance(price_change, Mapping) or multiplier.keys() != price_change.keys():
            raise ValueError("Supply one price movement per basket leg")
        return sum(_linear(m, contracts, number(price_change[k], "change")) for k, m in multiplier.items())
    return _linear(multiplier, contracts, number(price_change, "change"))
