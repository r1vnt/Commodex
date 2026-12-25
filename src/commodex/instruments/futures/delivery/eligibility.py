"""What may be delivered against a contract, and who chooses.

:class:`DeliverableSpec` lists the deliverable grades, brands, origins and
locations and the delivery window. An empty list means the contract does not
restrict that dimension; it is never read as "nothing is deliverable".

The seller usually chooses grade, location and day. :class:`DeliveryRights`
records those rights and :class:`DeliveryChoice` the choice actually made.
Which choice is cheapest to deliver is a pricing question, not answered here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from ..base import FuturesInstrument
from ..exceptions import FuturesValidationError
from ..expiry.dates import contract_dates
from ..types import exact_decimal

__all__ = [
    "ChoiceDimension",
    "DeliverableSpec",
    "DeliveryCandidate",
    "DeliveryChoice",
    "DeliveryRights",
    "EligibilityResult",
    "EligibilityStatus",
    "check_eligibility",
    "deliverable_spec",
    "delivery_rights",
]


class ChoiceDimension(StrEnum):
    GRADE = "grade"
    BRAND = "brand"
    ORIGIN = "origin"
    LOCATION = "location"
    DAY = "day"


def _names(values, name) -> frozenset[str]:
    out = []
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise FuturesValidationError(f"{name} entries are non-empty identifiers")
        out.append(value.strip())
    return frozenset(out)


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliverableSpec:
    instrument_id: str
    grades: frozenset[str] = frozenset()
    brands: frozenset[str] = frozenset()
    origins: frozenset[str] = frozenset()
    locations: frozenset[str] = frozenset()
    first_day: date | None = None
    last_day: date | None = None
    source: str = "contract terms"

    def __post_init__(self):
        for name in ("grades", "brands", "origins", "locations"):
            object.__setattr__(self, name, _names(getattr(self, name), name))
        if self.first_day and self.last_day and self.last_day < self.first_day:
            raise FuturesValidationError("The delivery window ends before it starts")

    def restricts(self, dimension: ChoiceDimension | str) -> bool:
        dimension = ChoiceDimension(dimension)
        if dimension is ChoiceDimension.DAY:
            return self.first_day is not None or self.last_day is not None
        return bool(getattr(self, {"grade": "grades", "brand": "brands", "origin": "origins",
                                   "location": "locations"}[dimension.value]))


def deliverable_spec(instrument: FuturesInstrument, *, brands=(), origins=(), grades=None, locations=None,
                     source: str = "contract terms") -> DeliverableSpec:
    """The spec from ``instrument``'s delivery terms and its first and last delivery days.

    Brands and origins are usually published lists outside the contract
    terms, so they are supplied.
    """
    terms = instrument.delivery_terms
    if terms is None or not instrument.settlement_terms.deliverable:
        raise FuturesValidationError(f"{instrument.instrument_id} is not physically deliverable")
    dates = contract_dates(instrument)
    first = dates.first_delivery or terms.delivery_start
    last = dates.last_delivery or terms.delivery_end
    return DeliverableSpec(
        instrument_id=str(instrument.instrument_id),
        grades=grades if grades is not None else tuple(str(g.grade_id) for g in terms.grades),
        locations=locations if locations is not None else tuple(str(loc.location_id) for loc in terms.locations),
        brands=brands, origins=origins, first_day=first, last_day=last, source=source)


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryCandidate:
    """What a seller proposes to deliver."""

    quantity: Decimal
    unit: str
    grade: str | None = None
    brand: str | None = None
    origin: str | None = None
    location: str | None = None
    delivery_day: date | None = None
    produced_on: date | None = None  # for age allowances

    def __post_init__(self):
        object.__setattr__(self, "quantity", exact_decimal(self.quantity, "quantity", positive=True,
                                                           allow_zero=False))
        if not isinstance(self.unit, str) or not self.unit.strip():
            raise FuturesValidationError("A candidate states its quantity unit")


class EligibilityStatus(StrEnum):
    ELIGIBLE = "eligible"
    INELIGIBLE = "ineligible"  # a stated detail breaks the rules
    INCOMPLETE = "incomplete"  # nothing stated breaks the rules, but restricted details are still to be declared


@dataclass(frozen=True, slots=True, kw_only=True)
class EligibilityResult:
    eligible: bool
    reasons: tuple[str, ...] = ()  # why not, one per failed dimension
    unchecked: tuple[ChoiceDimension, ...] = ()  # restricted by the spec but not stated by the candidate

    @property
    def status(self) -> EligibilityStatus:
        if self.eligible:
            return EligibilityStatus.ELIGIBLE
        if len(self.reasons) == len(self.unchecked):  # the only reasons are details not yet stated
            return EligibilityStatus.INCOMPLETE
        return EligibilityStatus.INELIGIBLE


def check_eligibility(spec: DeliverableSpec, candidate: DeliveryCandidate) -> EligibilityResult:
    """Whether ``candidate`` meets ``spec``. A restricted dimension the candidate leaves blank is unchecked,
    and an unchecked dimension makes the candidate ineligible: eligibility is never assumed."""
    reasons, unchecked = [], []
    for dimension, allowed in (("grade", spec.grades), ("brand", spec.brands), ("origin", spec.origins),
                               ("location", spec.locations)):
        if not allowed:
            continue
        value = getattr(candidate, dimension)
        if value is None:
            unchecked.append(ChoiceDimension(dimension))
        elif value not in allowed:
            reasons.append(f"{dimension} {value} is not deliverable (allowed: {', '.join(sorted(allowed))})")
    if spec.restricts(ChoiceDimension.DAY):
        day = candidate.delivery_day
        if day is None:
            unchecked.append(ChoiceDimension.DAY)
        elif (spec.first_day and day < spec.first_day) or (spec.last_day and day > spec.last_day):
            reasons.append(f"delivery day {day} is outside {spec.first_day} to {spec.last_day}")
    reasons.extend(f"{d.value} is not stated" for d in unchecked)
    return EligibilityResult(eligible=not reasons, reasons=tuple(reasons), unchecked=tuple(unchecked))


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryRights:
    """Who chooses each delivery dimension."""

    chooser: str  # "seller" or "buyer"
    dimensions: frozenset[ChoiceDimension]
    source: str = "contract terms"

    def __post_init__(self):
        if self.chooser not in ("seller", "buyer"):
            raise FuturesValidationError("The chooser is the seller or the buyer")
        object.__setattr__(self, "dimensions", frozenset(ChoiceDimension(d) for d in self.dimensions))

    def chooses(self, party: str, dimension: ChoiceDimension | str) -> bool:
        return party == self.chooser and ChoiceDimension(dimension) in self.dimensions


def delivery_rights(instrument: FuturesInstrument, dimensions=("grade", "location", "day")) -> DeliveryRights:
    terms = instrument.delivery_terms
    if terms is None:
        raise FuturesValidationError(f"{instrument.instrument_id} has no delivery terms")
    return DeliveryRights(chooser=terms.tender_by, dimensions=frozenset(dimensions))


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryChoice:
    """One choice made under :class:`DeliveryRights`."""

    dimension: ChoiceDimension
    value: str
    chosen_by: str
    chosen_at: datetime

    def __post_init__(self):
        object.__setattr__(self, "dimension", ChoiceDimension(self.dimension))
        if not isinstance(self.chosen_at, datetime) or self.chosen_at.utcoffset() is None:
            raise FuturesValidationError("chosen_at must be timezone-aware")

    def check(self, rights: DeliveryRights) -> None:
        if not rights.chooses(self.chosen_by, self.dimension):
            raise FuturesValidationError(f"The {self.chosen_by} has no right to choose the {self.dimension.value}")
