"""Future conversion or processing of input commodities (tolling).

The customer supplies inputs and keeps title; the converter returns outputs
at contractual yields for a tolling fee per unit of input (the unit
charge). :meth:`TollingCommitment.expected_outputs` applies the agreed
yields and :meth:`yield_shortfalls` compares supplied outputs with any
guaranteed yields.

A refinery or power-plant tolling agreement (spark spreads, dispatch,
heat rates, optionality) is far richer than this profile and belongs to a
dedicated Tolling instrument family.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from types import MappingProxyType

from ...specifications.identifiers import _text
from ..commodity import fraction, references
from ..exceptions import ForwardValidationError, MissingForwardInputError
from ..quantities.fixed import QuantityAmount
from .common import ServiceCommitment

__all__ = ["TollingCommitment"]


def _yields(values, name):
    result = {_text(k, "output"): fraction(v, f"{k} {name}") for k, v in dict(values).items()}
    if sum(result.values()) > 1:
        raise ForwardValidationError(f"{name.capitalize()}s cannot exceed the input")
    return result


@dataclass(frozen=True, slots=True, kw_only=True)
class TollingCommitment(ServiceCommitment):
    """Yields are fractions of input by quantity in the input unit; outputs are in the same unit."""

    dedicated_family = "tolling"

    inputs: tuple[str, ...]
    yields: Mapping[str, Decimal]
    guaranteed_yields: Mapping[str, Decimal] = field(default_factory=dict)
    title_retained_by_customer: bool = True

    def __post_init__(self):
        ServiceCommitment.__post_init__(self)
        inputs = references(self.inputs, "input")
        if not inputs:
            raise ForwardValidationError("Name the input commodities")
        object.__setattr__(self, "inputs", inputs)
        yields = _yields(self.yields, "yield")
        if not yields:
            raise ForwardValidationError("State the contractual yields")
        guaranteed = _yields(self.guaranteed_yields, "guaranteed yield")
        if stray := set(guaranteed) - set(yields):
            raise ForwardValidationError(f"Guaranteed yields for unlisted outputs {sorted(stray)}")
        if any(guaranteed[k] > yields[k] for k in guaranteed):
            raise ForwardValidationError("A guaranteed yield cannot exceed the contractual yield")
        object.__setattr__(self, "yields", MappingProxyType(yields))
        object.__setattr__(self, "guaranteed_yields", MappingProxyType(guaranteed))

    def expected_outputs(self, supplied: QuantityAmount) -> dict[str, QuantityAmount]:
        return {name: supplied.scaled(share) for name, share in self.yields.items()}

    def yield_shortfalls(self, supplied: QuantityAmount, outputs: Mapping[str, QuantityAmount]) -> dict[str, QuantityAmount]:
        """Output below the guaranteed yield, by product."""
        if missing := set(self.guaranteed_yields) - set(outputs):
            raise MissingForwardInputError(f"Missing output quantities {sorted(missing)}")
        result = {}
        for name, share in self.guaranteed_yields.items():
            floor = supplied.scaled(share)
            actual = outputs[name].to(floor.unit)
            if actual.exact < floor.exact:
                result[name] = floor - actual
        return result
