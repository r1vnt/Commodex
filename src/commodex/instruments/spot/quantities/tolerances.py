"""Operational compliance and a party's right to elect are independent."""

from dataclasses import dataclass

from ....core.conventions.quantity.tolerances import (
    QuantityToleranceOptionHolder as OptionHolder, QuantityToleranceRule,
)
from ....core.units import Q_
from ...observables.quantities.types import QuantityStage
from ...specifications.quantity.tolerances import QuantityToleranceSpecification
from ..exceptions import SpotValidationError
from .measured import derived


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotTolerance:
    rule: QuantityToleranceRule
    operational: bool = False
    election_holder: OptionHolder | None = None

    def __post_init__(self):
        QuantityToleranceSpecification(rule=self.rule)
        if type(self.operational) is not bool:
            raise SpotValidationError("Specify whether the tolerance is operational")
        if self.rule.under_quantity is not None or self.rule.over_quantity is not None:
            if not self.rule.quantity_unit:
                raise SpotValidationError("Absolute tolerances require a unit")
        if self.election_holder is not None:
            holder = OptionHolder(self.election_holder)
            if self.operational or holder == OptionHolder.OPERATIONAL or holder != self.rule.option_holder:
                raise SpotValidationError("Incompatible election rights")
            object.__setattr__(self, "election_holder", holder)

    def _nominal(self, contracted):
        if contracted.quantity_stage != QuantityStage.CONTRACTED:
            raise SpotValidationError("Expected a contracted quantity")
        return contracted.convert_unit(self.rule.quantity_unit or contracted.unit)

    def bounds(self, contracted):
        nominal = self._nominal(contracted)
        bounds = QuantityToleranceSpecification(rule=self.rule).bounds(nominal.value)
        return tuple(
            derived(contracted, Q_(value, nominal.unit), stage, rule=stage.value, operational=self.operational)
            for value, stage in ((bounds.min_quantity, QuantityStage.MINIMUM), (bounds.max_quantity, QuantityStage.MAXIMUM))
        )

    def evaluate(self, contracted, actual):
        nominal = self._nominal(contracted)
        if (contracted.commodity != actual.commodity or contracted.measurement_basis != actual.measurement_basis
                or contracted.reference_conditions != actual.reference_conditions):
            raise SpotValidationError("Align commodity and measurement basis before evaluating a tolerance")
        return QuantityToleranceSpecification(rule=self.rule).evaluate(
            nominal.value, actual.convert_unit(nominal.unit).value,
        )
