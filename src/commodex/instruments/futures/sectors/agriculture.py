"""Agricultural futures: grains and oilseeds, and softs.

Crop years
----------
A crop year is configuration (its first month and day); each contract
belongs to the crop year in which its delivery period starts. A roll or a
spread from an old-crop contract to a new-crop contract compares two
different harvests, so :func:`crop_transition` flags it rather than letting
it pass as an ordinary calendar roll.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum
from itertools import combinations, pairwise
from types import MappingProxyType
from typing import ClassVar

from ..base import FuturesInstrument
from ..delivery.adjustments import (
    AdjustmentLine,
    AgeAllowance,
    DeliveryAdjustmentTerms,
    InvoiceAdjustments,
    adjustments_for,
)
from ..delivery.eligibility import DeliverableSpec, DeliveryCandidate, deliverable_spec
from ..exceptions import FuturesValidationError
from ..structures.multi_leg import FuturesStructureDefinition
from .common import SectorContract, table

__all__ = [
    "CropTransition",
    "CropYear",
    "DeliveryDocument",
    "GrainFuture",
    "SoftFuture",
    "crop_transition",
    "crop_transitions_in",
    "roll_flags",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class CropYear:
    """A crop year starting on ``start_month``/``start_day`` (for example 1 June for wheat).

    ``assignments`` maps instrument ids to the crop year the exchange
    assigns them explicitly, for contracts the date rule would place
    differently (for example a delivery month straddling the boundary).
    """

    start_month: int
    start_day: int = 1
    source: str = "product rules"
    assignments: Mapping[str, int] = field(default_factory=dict)

    def __post_init__(self):
        try:
            date(2001, self.start_month, self.start_day)  # not 29 February: every year needs the date
        except (TypeError, ValueError) as error:
            raise FuturesValidationError("A crop year starts on a valid month and day") from error
        assignments = dict(self.assignments)
        if any(type(v) is not int for v in assignments.values()):
            raise FuturesValidationError("Assigned crop years are years")
        object.__setattr__(self, "assignments", MappingProxyType({str(k): v for k, v in assignments.items()}))

    def crop_of_contract(self, instrument: FuturesInstrument) -> int:
        """The crop year of ``instrument``: an explicit assignment, else its delivery start."""
        assigned = self.assignments.get(str(instrument.instrument_id))
        return assigned if assigned is not None else self.crop_of(_delivery_start(instrument))

    def crop_of(self, day: date) -> int:
        """The crop year ``day`` belongs to, named by the calendar year it starts in."""
        return day.year if (day.month, day.day) >= (self.start_month, self.start_day) else day.year - 1

    def label(self, crop: int) -> str:
        return f"{crop}/{(crop + 1) % 100:02d}"


def _delivery_start(instrument: FuturesInstrument) -> date:
    terms = instrument.delivery_terms
    if terms is not None and terms.delivery_start is not None:
        return terms.delivery_start
    return instrument.maturity.start


@dataclass(frozen=True, slots=True, kw_only=True)
class CropTransition:
    """Whether moving from ``first`` to ``second`` crosses crop years."""

    first: str
    second: str
    first_crop: str
    second_crop: str
    crosses: bool

    @property
    def note(self) -> str:
        if not self.crosses:
            return f"{self.first} and {self.second} both price the {self.first_crop} crop"
        return (f"{self.first} prices the {self.first_crop} crop and {self.second} the {self.second_crop} crop: "
                "different harvests, not a pure calendar roll")


def crop_transition(first: FuturesInstrument, second: FuturesInstrument, crop_year: CropYear) -> CropTransition:
    """The crop-year flag for a roll or spread from ``first`` to ``second`` (same product)."""
    if first.product_id != second.product_id:
        raise FuturesValidationError("Crop years compare maturities of one product")
    a, b = crop_year.crop_of_contract(first), crop_year.crop_of_contract(second)
    return CropTransition(first=str(first.instrument_id), second=str(second.instrument_id),
                          first_crop=crop_year.label(a), second_crop=crop_year.label(b), crosses=a != b)


def crop_transitions_in(structure: FuturesStructureDefinition, crop_year: CropYear) -> tuple[CropTransition, ...]:
    """Every pair of same-product legs in ``structure`` that prices different crops."""
    found = []
    for a, b in combinations(structure.legs, 2):
        if a.instrument.product_id == b.instrument.product_id:
            transition = crop_transition(a.instrument, b.instrument, crop_year)
            if transition.crosses:
                found.append(transition)
    return tuple(found)


# -- grains and oilseeds --------------------------------------------------------

class DeliveryDocument(StrEnum):
    SHIPPING_CERTIFICATE = "shipping_certificate"
    WAREHOUSE_RECEIPT = "warehouse_receipt"


@dataclass(frozen=True, slots=True, kw_only=True)
class GrainFuture(SectorContract):
    """Grains and oilseeds: quoted per bushel (often in cents), crop years, certificates or receipts."""

    sector: ClassVar[str] = "grains and oilseeds"

    crop_year: CropYear
    delivery_document: DeliveryDocument | None = None

    def _check(self) -> None:
        if not isinstance(self.crop_year, CropYear):
            self._fail("crop_year is a CropYear")
        if self.deliverable:
            self._require_deliverable("Grain delivery")
            if self.delivery_document is None:
                self._fail("a deliverable grain contract states shipping certificates or warehouse receipts")
            object.__setattr__(self, "delivery_document", DeliveryDocument(self.delivery_document))
        elif self.delivery_document is not None:
            self._fail("a cash-settled contract delivers no documents")

    @property
    def quoted_in_cents(self) -> bool:
        """True when the quoted price is in hundredths of the settlement currency."""
        return self.contract.economics.price_scale == Decimal("0.01")

    @property
    def crop(self) -> str:
        return self.crop_year.label(self.crop_year.crop_of_contract(self.contract))

    def roll_to(self, other: FuturesInstrument | GrainFuture) -> CropTransition:
        """The crop flag for rolling from this contract into ``other``."""
        target = other.contract if isinstance(other, GrainFuture) else other
        return crop_transition(self.contract, target, self.crop_year)


# -- softs ------------------------------------------------------------------------

@dataclass(frozen=True, slots=True, kw_only=True)
class SoftFuture(SectorContract):
    """Softs: origin differentials, grading, and age and location allowances.

    Grading and location allowances use the generic delivery adjustment
    terms; the origin differential is added as its own invoice line.
    """

    sector: ClassVar[str] = "softs"

    origin_differentials: Mapping[str, Decimal] = field(default_factory=dict)
    grade_differentials: Mapping[str, Decimal] = field(default_factory=dict)
    location_allowances: Mapping[str, Decimal] = field(default_factory=dict)
    age_allowance: AgeAllowance | None = None
    source: str = ""

    def _check(self) -> None:
        self._require_deliverable("Soft commodity delivery")
        for name in ("origin_differentials", "grade_differentials", "location_allowances"):
            object.__setattr__(self, name, table(getattr(self, name), name.replace("_", " ")))
        self._require_known_grades(self.grade_differentials, "grade_differentials")
        self._require_known_locations(self.location_allowances, "location_allowances")
        stated = self.origin_differentials or self.grade_differentials or self.location_allowances \
            or self.age_allowance is not None
        if stated and not self.source.strip():
            self._fail("differentials and allowances name their source")

    def adjustment_terms(self) -> DeliveryAdjustmentTerms:
        return DeliveryAdjustmentTerms(grade_differentials=self.grade_differentials,
                                       location_differentials=self.location_allowances,
                                       age_allowance=self.age_allowance, source=self.source or "product rules")

    def deliverable_spec(self, **kwargs) -> DeliverableSpec:
        """Eligibility, restricted to the origins with a stated differential."""
        return deliverable_spec(self.contract, origins=tuple(self.origin_differentials), **kwargs)

    def invoice_adjustments(self, candidate: DeliveryCandidate) -> InvoiceAdjustments:
        """Grade, location, age and origin adjustments for ``candidate``."""
        base = adjustments_for(self.adjustment_terms(), candidate)
        if not self.origin_differentials:
            return base
        if candidate.origin is None or candidate.origin not in self.origin_differentials:
            raise FuturesValidationError(f"No origin differential is defined for {candidate.origin!r}")
        value = self.origin_differentials[candidate.origin]
        return InvoiceAdjustments(factor=base.factor, differential=base.differential + value,
                                  lines=(*base.lines, AdjustmentLine(term="origin_differential",
                                                                     key=candidate.origin, value=value)))


def roll_flags(contracts: Iterable[GrainFuture]) -> tuple[CropTransition, ...]:
    """Crop flags for rolling through ``contracts`` in order."""
    return tuple(a.roll_to(b) for a, b in pairwise(contracts))
