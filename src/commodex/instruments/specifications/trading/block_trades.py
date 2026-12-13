"""Published block thresholds in the venue size rule's unit."""

from dataclasses import dataclass
from decimal import Decimal

from ..quantity.validation import positive


@dataclass(frozen=True, slots=True)
class BlockTradeSpecification:
    eligible: bool
    minimum: Decimal | None = None

    def __post_init__(self):
        if type(self.eligible) is not bool:
            raise TypeError("Block eligibility must be boolean")
        if self.minimum is not None:
            if not self.eligible:
                raise ValueError("Ineligible block trades cannot have a threshold")
            object.__setattr__(self, "minimum", positive(self.minimum, "minimum"))
