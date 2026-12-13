"""Apply Core tolerance rules to caller-aggregated periods or individual cargoes."""

from dataclasses import dataclass

from ....core.conventions.quantity import (
    QuantityToleranceOptionHolder, QuantityToleranceRule,
    compute_tolerance_bounds, evaluate_quantity_tolerance,
)
from .enums import ToleranceScope
from .validation import number, unit_name
from .variable_quantity import VariableQuantity


@dataclass(frozen=True, slots=True)
class QuantityToleranceSpecification:
    rule: QuantityToleranceRule
    scope: ToleranceScope = ToleranceScope.CUMULATIVE
    quality_factor: VariableQuantity | None = None

    def __post_init__(self):
        if not isinstance(self.rule, QuantityToleranceRule):
            raise TypeError("Expected Core QuantityToleranceRule")
        if self.rule.quantity_unit is not None:
            unit_name(self.rule.quantity_unit)
        object.__setattr__(self, "scope", ToleranceScope(self.scope))
        if self.quality_factor is not None and not isinstance(self.quality_factor, VariableQuantity):
            raise TypeError("Expected a contractual quality factor")

    def _nominal(self, nominal, inputs):
        nominal = number(nominal, "nominal", minimum=0)
        return nominal if self.quality_factor is None else nominal * self.quality_factor.resolve(inputs)

    def bounds(self, nominal, *, inputs=None):
        return compute_tolerance_bounds(self._nominal(nominal, inputs), self.rule)

    def evaluate(self, nominal, actual, *, inputs=None):
        return evaluate_quantity_tolerance(self._nominal(nominal, inputs), actual, self.rule)
