"""Commercial treatment uses Core adjustment, rejection and payability rules."""

from dataclasses import dataclass

from ....core.conventions.quality import (
    PiecewiseBand, QualityAdjustmentMode, QualityAdjustmentRule, QualityPenaltyRule,
    QualityPremiumRule, QualityRejectionRule, RejectionAction, evaluate_attribute_specification,
)
from ..identifiers import _text
from ..quotation.validation import decimal


@dataclass(frozen=True, slots=True)
class QualityDifferential:
    """A signed treatment/refining charge reference is resolved externally."""

    attribute_id: str
    adjustment: QualityAdjustmentRule | None = None
    rejection: QualityRejectionRule | None = None
    charge_reference: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "attribute_id", _text(self.attribute_id, "attribute_id"))
        if self.adjustment is not None:
            if not isinstance(self.adjustment, QualityAdjustmentRule):
                raise TypeError("Expected Core QualityAdjustmentRule")
            if self.adjustment.formula is not None:
                raise ValueError("Reference external calculations by ID instead of embedding callables")
        if self.rejection is not None and not isinstance(self.rejection, QualityRejectionRule):
            raise TypeError("Expected Core QualityRejectionRule")
        if self.charge_reference is not None:
            object.__setattr__(self, "charge_reference", _text(self.charge_reference, "charge_reference"))
        if self.adjustment is None and self.rejection is None and self.charge_reference is None:
            raise ValueError("Supply an adjustment, rejection or charge reference")

    @classmethod
    def fixed(cls, attribute_id, amount, unit):
        """A positive amount is a premium and a negative amount is a penalty."""
        rule = QualityAdjustmentRule(
            QualityAdjustmentMode.PIECEWISE, adjustment_unit=unit,
            bands=(PiecewiseBand(None, None, flat_adjustment=decimal(amount)),),
        )
        return cls(attribute_id, rule)

    @classmethod
    def linear(cls, attribute_id, rate, unit, *, reference_value):
        rule = QualityAdjustmentRule(
            QualityAdjustmentMode.PIECEWISE, adjustment_unit=unit,
            bands=(PiecewiseBand(None, None, rate_per_unit=rate, reference_value=reference_value),),
        )
        return cls(attribute_id, rule)

    @classmethod
    def payable_content(cls, attribute_id, factor, *, slope=0):
        """A Core payability factor, optionally varying about the grade target."""
        return cls(attribute_id, QualityAdjustmentRule(
            QualityAdjustmentMode.MULTIPLICATIVE_FACTOR, factor=factor, factor_slope=slope,
        ))

    def evaluate(self, attribute, normalised_value):
        if attribute.attribute_id != self.attribute_id or not attribute.is_numeric:
            raise ValueError("Differential requires its specified numerical attribute")
        spec = attribute.limits.as_core(
            attribute.attribute_id, attribute.unit, adjustment_rule=self.adjustment,
            rejection_rule=self.rejection,
        )
        return evaluate_attribute_specification(spec, normalised_value)

    def resolve_charge(self, charges):
        if self.charge_reference is None:
            return None
        if self.charge_reference not in charges:
            raise ValueError(f"Missing external charge {self.charge_reference}")
        return decimal(charges[self.charge_reference], "charge")
