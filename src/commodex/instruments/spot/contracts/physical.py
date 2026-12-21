"""Physical allocations and externally evidenced fulfilment in the stated contract unit."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ....core.conventions.delivery.enums import ToleranceOptionHolder
from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ...specifications.quantity.minimum_delivery import DeliveryQuantityLimits
from ..exceptions import (
    QuantityToleranceError,
    SpotValidationError,
)
from ..references import CommodityReference, GradeReference, LocationReference


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryInstalment:
    instalment_id: str
    quantity: Decimal
    delivery_date: date
    grade: GradeReference
    location: LocationReference
    acceptance_condition: str | None = None
    eligible_substitutes: tuple[CommodityReference, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "instalment_id", _text(self.instalment_id, "instalment"))
        object.__setattr__(self, "quantity", _exact_decimal(self.quantity, "instalment quantity"))
        if self.quantity <= 0 or type(self.delivery_date) is not date:
            raise SpotValidationError("Expected a positive instalment and a delivery date")
        if not isinstance(self.grade, GradeReference) or not isinstance(self.location, LocationReference):
            raise SpotValidationError("Expected grade and location references")
        if self.acceptance_condition is not None:
            object.__setattr__(self, "acceptance_condition", _text(self.acceptance_condition, "condition"))
        object.__setattr__(self, "eligible_substitutes", tuple(self.eligible_substitutes))
        if not all(isinstance(c, CommodityReference) for c in self.eligible_substitutes):
            raise SpotValidationError("Invalid commodity substitutes")


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryReport:
    record_id: str
    instalment_id: str
    quantity: Decimal
    unit: str
    commodity: CommodityReference
    grade: GradeReference
    location: LocationReference
    accepted: bool | None = None
    evidence_reference: str | None = None

    def __post_init__(self):
        for name in ("record_id", "instalment_id", "unit"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        object.__setattr__(self, "quantity", _exact_decimal(self.quantity, "delivered quantity"))
        if self.quantity <= 0 or (self.accepted is not None and type(self.accepted) is not bool):
            raise SpotValidationError("Invalid delivery report")
        if self.evidence_reference is not None:
            object.__setattr__(self, "evidence_reference", _text(self.evidence_reference, "evidence"))


@dataclass(frozen=True, slots=True)
class Fulfilment:
    unit: str
    accepted: Decimal
    pending: Decimal
    rejected: Decimal
    outstanding: Decimal

    @property
    def complete(self) -> bool:
        return self.outstanding == 0 and self.pending == 0


@dataclass(frozen=True, slots=True, kw_only=True)
class PhysicalTerms:
    limits: DeliveryQuantityLimits
    instalments: tuple[DeliveryInstalment, ...] = ()
    election_holder: ToleranceOptionHolder | None = None

    def __post_init__(self):
        if not isinstance(self.limits, DeliveryQuantityLimits):
            raise SpotValidationError("Expected quantity limits")
        items = tuple(self.instalments)
        if not all(isinstance(item, DeliveryInstalment) for item in items):
            raise SpotValidationError("Expected delivery instalments")
        if len({item.instalment_id for item in items}) != len(items):
            raise SpotValidationError("Duplicate instalment ID")
        object.__setattr__(self, "instalments", items)
        if self.election_holder is not None:
            object.__setattr__(self, "election_holder", ToleranceOptionHolder(self.election_holder))

    def validate_quantity(self, quantity):
        try:
            self.limits.validate(quantity)
        except ValueError as exc:
            raise QuantityToleranceError("Quantity outside contract limits") from exc
        if self.instalments and sum(item.quantity for item in self.instalments) != quantity:
            raise SpotValidationError("Instalment quantities must match the elected quantity")

    def evaluate(self, commodity, reports, *, partial_permitted: bool) -> Fulfilment:
        """Count accepted performance only. Reports must use the contractual grade and point."""
        by_id = {item.instalment_id: item for item in self.instalments}
        if not by_id:
            raise SpotValidationError("Supply the delivery allocation before evaluating performance")
        remaining = {key: item.quantity for key, item in by_id.items()}
        seen = set()
        accepted = pending = rejected = Decimal(0)
        for report in reports:
            if not isinstance(report, DeliveryReport) or report.record_id in seen:
                raise SpotValidationError("Invalid or duplicate delivery report")
            seen.add(report.record_id)
            item = by_id.get(report.instalment_id)
            if item is None or report.unit != self.limits.unit:
                raise SpotValidationError("Unknown instalment or incompatible delivery unit")
            if report.grade != item.grade or report.location != item.location:
                raise SpotValidationError("Delivery grade or location does not match the allocation")
            if report.commodity != commodity and report.commodity not in item.eligible_substitutes:
                raise SpotValidationError("Unauthorised substitute")
            if report.accepted is False:
                rejected += report.quantity
                continue
            if item.acceptance_condition and report.accepted and not report.evidence_reference:
                raise SpotValidationError("Conditional acceptance requires supplied evidence")
            remaining[item.instalment_id] -= report.quantity
            if remaining[item.instalment_id] < 0 or (not partial_permitted and remaining[item.instalment_id]):
                raise SpotValidationError("Delivery outside the permitted instalment quantity")
            if report.accepted is None:
                pending += report.quantity
            else:
                accepted += report.quantity
        return Fulfilment(self.limits.unit, accepted, pending, rejected, sum(remaining.values()) + pending)
