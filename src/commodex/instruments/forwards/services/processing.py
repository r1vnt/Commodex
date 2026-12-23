"""Future processing services.

The provider processes the customer's input (crushing, milling, refining,
drying, blending) to an output specification, with an agreed processing
loss allowance. Output beyond the allowance is owed to the customer; a
shortfall below it is reported. Detailed process models belong elsewhere.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..commodity import fraction
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import ServiceCommitment

__all__ = ["ProcessingCommitment"]


@dataclass(frozen=True, slots=True, kw_only=True)
class ProcessingCommitment(ServiceCommitment):
    dedicated_family = "processing"

    process: str
    input_commodity: str
    output_specification_reference: str
    loss_allowance: Decimal = Decimal(0)

    def __post_init__(self):
        ServiceCommitment.__post_init__(self)
        for name in ("process", "input_commodity", "output_specification_reference"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        object.__setattr__(self, "loss_allowance", fraction(self.loss_allowance, "loss allowance"))

    def minimum_output(self, processed: QuantityAmount) -> QuantityAmount:
        """Input less the agreed processing loss."""
        return processed.scaled(1 - self.loss_allowance)

    def output_problem(self, processed: QuantityAmount, returned: QuantityAmount) -> str | None:
        minimum = self.minimum_output(processed)
        if returned.to(minimum.unit).exact < minimum.exact:
            short = minimum - returned.to(minimum.unit)
            return f"output is {short.magnitude} {short.unit} below the loss allowance"
        if returned.to(minimum.unit).exact > processed.exact:
            raise ForwardValidationError("Output cannot exceed the processed input")
        return None
