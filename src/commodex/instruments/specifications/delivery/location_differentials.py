"""Signed contractual adjustments per quoted unit. Market data is caller-supplied."""

from dataclasses import dataclass
from decimal import Decimal

from ....core.conventions import EffectivePeriod
from ..identifiers import GradeId, LocationId, _text
from ..quotation import PriceUnit
from ..quotation.validation import decimal
from .enums import LocationAdjustmentType as Kind
from .location_registry import _active


@dataclass(frozen=True, slots=True)
class LocationDifferential:
    """Percentage amounts are signed fractions. A spread is reference minus comparison.

    Transport and custom formula references identify externally supplied signed
    adjustments. Quality-location adjustments take a signed amount for one grade.
    All numeric inputs must use the declared price unit.
    """

    location_id: LocationId
    kind: Kind
    unit: PriceUnit
    amount: Decimal | None = None
    reference_id: str | None = None
    comparison_id: str | None = None
    grade_id: GradeId | None = None
    effective_period: EffectivePeriod = EffectivePeriod()

    def __post_init__(self):
        object.__setattr__(self, "location_id", LocationId(self.location_id))
        object.__setattr__(self, "kind", Kind(self.kind))
        if not isinstance(self.unit, PriceUnit) or not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("Expected a PriceUnit and EffectivePeriod")
        if self.amount is not None:
            object.__setattr__(self, "amount", decimal(self.amount, "amount"))
        for key in ("reference_id", "comparison_id"):
            if getattr(self, key) is not None:
                object.__setattr__(self, key, _text(getattr(self, key), key))
        if self.grade_id is not None:
            object.__setattr__(self, "grade_id", GradeId(self.grade_id))
        needs_amount = self.kind in (
            Kind.FIXED_PREMIUM, Kind.FIXED_DISCOUNT, Kind.PERCENTAGE, Kind.QUALITY_LOCATION
        )
        needs_reference = self.kind in (
            Kind.PERCENTAGE, Kind.REFERENCE_SPREAD, Kind.TRANSPORTATION, Kind.CUSTOM_FORMULA
        )
        if needs_amount != (self.amount is not None):
            raise ValueError(f"Incorrect amount for {self.kind}")
        if needs_reference != (self.reference_id is not None):
            raise ValueError(f"Incorrect reference_id for {self.kind}")
        if (self.kind == Kind.REFERENCE_SPREAD) != (self.comparison_id is not None):
            raise ValueError("Only reference spreads require a comparison_id")
        if self.kind == Kind.REFERENCE_SPREAD and self.reference_id == self.comparison_id:
            raise ValueError("Spread requires two distinct references")
        if self.kind == Kind.QUALITY_LOCATION and self.grade_id is None:
            raise ValueError("Quality-location adjustment requires grade_id")
        if self.kind in (Kind.FIXED_PREMIUM, Kind.FIXED_DISCOUNT) and self.amount < 0:
            raise ValueError("Supply a nonnegative premium or discount magnitude")

    def applies_to(self, location_id, context):
        if self.location_id != location_id or not _active(self.effective_period, context.effective_date):
            return False
        if self.grade_id is not None and context.grade_id is None:
            raise ValueError("Grade-dependent differential requires grade_id")
        return self.grade_id in (None, context.grade_id)

    def adjustment(self, inputs=None) -> Decimal:
        def read(key):
            if inputs is None or key not in inputs:
                raise ValueError(f"Missing external adjustment input {key}")
            return decimal(inputs[key], key)

        if self.kind == Kind.FIXED_DISCOUNT:
            return -self.amount
        if self.kind == Kind.PERCENTAGE:
            return self.amount * read(self.reference_id)
        if self.kind == Kind.REFERENCE_SPREAD:
            return read(self.reference_id) - read(self.comparison_id)
        if self.kind in (Kind.TRANSPORTATION, Kind.CUSTOM_FORMULA):
            return read(self.reference_id)
        return self.amount
