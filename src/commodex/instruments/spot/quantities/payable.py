"""Explicit selection and limitation of the quantity used for consideration."""

from dataclasses import dataclass
from decimal import Decimal

from ....core.units import Q_
from ...cashflows.money import _exact_decimal
from ...observables.quantities.types import QuantityStage
from ...specifications.identifiers import _text
from ...specifications.quantity.validation import unit_name
from ..exceptions import SpotValidationError
from .measured import derived


@dataclass(frozen=True, slots=True, kw_only=True)
class PayableQuantityRule:
    source_stage: QuantityStage
    rule_reference: str
    unit: str
    minimum: Decimal | None = None
    maximum: Decimal | None = None

    def __post_init__(self):
        object.__setattr__(self, "source_stage", QuantityStage(self.source_stage))
        object.__setattr__(self, "rule_reference", _text(self.rule_reference, "payable rule"))
        object.__setattr__(self, "unit", unit_name(self.unit))
        for key in ("minimum", "maximum"):
            if getattr(self, key) is not None:
                amount = _exact_decimal(getattr(self, key), key)
                if amount < 0:
                    raise SpotValidationError("Payable limits cannot be negative")
                object.__setattr__(self, key, amount)
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise SpotValidationError("Minimum payable quantity exceeds maximum")

    def apply(self, record):
        if record.quantity_stage != self.source_stage:
            raise SpotValidationError("Quantity stage does not match the contractual payable rule")
        amount = record.convert_unit(self.unit).value
        if self.minimum is not None:
            amount = max(self.minimum, amount)
        if self.maximum is not None:
            amount = min(self.maximum, amount)
        return derived(record, Q_(amount, self.unit), QuantityStage.PAYABLE, rule=self.rule_reference,
                       minimum=self.minimum, maximum=self.maximum)
