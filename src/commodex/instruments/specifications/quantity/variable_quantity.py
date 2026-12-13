"""External contractual inputs are supplied when resolving quantities."""

from dataclasses import dataclass
from decimal import Decimal

from ..identifiers import _text
from .validation import number


@dataclass(frozen=True, slots=True)
class VariableQuantity:
    input_id: str
    minimum: Decimal = Decimal(0)
    maximum: Decimal | None = None

    def __post_init__(self):
        object.__setattr__(self, "input_id", _text(self.input_id, "input_id"))
        object.__setattr__(self, "minimum", number(self.minimum, "minimum", minimum=0))
        if self.maximum is not None:
            object.__setattr__(self, "maximum", number(self.maximum, "maximum", minimum=self.minimum))

    def resolve(self, inputs):
        if inputs is None or self.input_id not in inputs:
            raise ValueError(f"Missing contractual input {self.input_id}")
        amount = number(inputs[self.input_id], self.input_id, minimum=self.minimum)
        if self.maximum is not None and amount > self.maximum:
            raise ValueError("Contractual input exceeds maximum")
        return amount
