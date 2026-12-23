"""Ore forwards: dry tonnage, moisture, iron content and impurity penalties.

Ores are bought on dry tonnes: the measured wet tonnes less the measured
moisture. The price follows iron (or other metal) content against a base
grade, either pro rata or per dry metric tonne unit (one percent of metal
in one dry tonne). Impurities above contractual thresholds are penalised
per dry tonne on an :class:`ImpurityScale`, and a reading above a rejection
level flags the cargo as rejectable instead of pricing it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from enum import StrEnum

from ...cashflows.money import Money, _exact_decimal
from ...specifications.identifiers import _text
from ..commodity import positive
from ..exceptions import ForwardValidationError, MissingForwardInputError
from ..quantities.fixed import QuantityAmount
from .common import MetalForward

__all__ = ["ImpurityScale", "MetalContentBasis", "OreForward", "OreSettlement"]


def _pct(value, name):
    value = _exact_decimal(value, name)
    if not 0 <= value <= 100:
        raise ForwardValidationError(f"{name} is a percentage from 0 to 100")
    return value


class MetalContentBasis(StrEnum):
    PRO_RATA = "pro_rata"
    PER_DMTU = "per_dmtu"


@dataclass(frozen=True, slots=True, kw_only=True)
class ImpurityScale:
    """``penalty`` per dry tonne for each ``step`` percentage points above ``threshold``.

    With ``whole_steps`` a part step counts as a full one; otherwise the
    penalty is pro rata. Above ``rejection`` the material may be rejected.
    """

    element: str
    threshold: Decimal
    step: Decimal
    penalty: Decimal
    rejection: Decimal | None = None
    whole_steps: bool = False

    def __post_init__(self):
        object.__setattr__(self, "element", _text(self.element, "impurity"))
        object.__setattr__(self, "threshold", _pct(self.threshold, "threshold"))
        object.__setattr__(self, "step", positive(self.step, "step"))
        object.__setattr__(self, "penalty", _exact_decimal(self.penalty, "penalty"))
        if self.penalty < 0:
            raise ForwardValidationError("An impurity penalty cannot be negative")
        if self.rejection is not None:
            object.__setattr__(self, "rejection", _pct(self.rejection, "rejection level"))
            if self.rejection <= self.threshold:
                raise ForwardValidationError("The rejection level must exceed the penalty threshold")

    def charge(self, reading) -> Decimal:
        excess = _pct(reading, self.element) - self.threshold
        if excess <= 0:
            return Decimal(0)
        steps = excess / self.step
        if self.whole_steps:
            steps = steps.to_integral_value(rounding=ROUND_CEILING)
        return steps * self.penalty


@dataclass(frozen=True, slots=True, kw_only=True)
class OreSettlement:
    wet_tonnes: QuantityAmount
    dry_tonnes: QuantityAmount
    unit_price: Decimal | None
    penalty_per_dry_tonne: Decimal
    rejectable: tuple[str, ...]
    amount: Money | None


@dataclass(frozen=True, slots=True, kw_only=True)
class OreForward(MetalForward):
    metal: str
    base_grade: Decimal
    content_basis: MetalContentBasis = MetalContentBasis.PRO_RATA
    impurities: tuple[ImpurityScale, ...] = ()

    def __post_init__(self):
        MetalForward.__post_init__(self)
        object.__setattr__(self, "metal", _text(self.metal, "metal"))
        object.__setattr__(self, "base_grade", _pct(self.base_grade, "base grade"))
        if self.base_grade == 0:
            raise ForwardValidationError("The base grade must be positive")
        object.__setattr__(self, "content_basis", MetalContentBasis(self.content_basis))
        object.__setattr__(self, "impurities", tuple(self.impurities))
        if any(not isinstance(i, ImpurityScale) for i in self.impurities):
            raise ForwardValidationError("Expected impurity scales")
        if len({i.element for i in self.impurities}) != len(self.impurities):
            raise ForwardValidationError("One impurity scale per element")

    @staticmethod
    def dry_tonnes(wet: QuantityAmount, moisture_pct) -> QuantityAmount:
        moisture = _pct(moisture_pct, "moisture")
        if moisture == 100:
            raise ForwardValidationError("Moisture must be below 100%")
        return wet.scaled(1 - moisture / 100)

    def content_price(self, base_price, grade) -> Decimal:
        """Price per dry tonne for a delivered metal grade.

        PRO_RATA: ``base_price x grade / base_grade``. PER_DMTU: ``base_price``
        is per dry metric tonne unit, so the price per dry tonne is
        ``base_price x grade``.
        """
        price = _exact_decimal(base_price, "base price")
        grade = _pct(grade, self.metal)
        if self.content_basis is MetalContentBasis.PER_DMTU:
            return price * grade
        return price * grade / self.base_grade

    def settle(self, wet: QuantityAmount, *, moisture_pct, assay: Mapping[str, object], base_price) -> OreSettlement:
        """Dry tonnes, the grade-adjusted price less impurity penalties, and the amount."""
        dry = self.dry_tonnes(wet, moisture_pct)
        needed = {self.metal} | {i.element for i in self.impurities}
        if missing := needed - set(assay):
            raise MissingForwardInputError(f"Missing assay values {sorted(missing)}")
        rejectable = tuple(i.element for i in self.impurities
                           if i.rejection is not None and _pct(assay[i.element], i.element) > i.rejection)
        penalty = sum((i.charge(assay[i.element]) for i in self.impurities), Decimal(0))
        if rejectable:
            return OreSettlement(wet_tonnes=wet, dry_tonnes=dry, unit_price=None, penalty_per_dry_tonne=penalty,
                                 rejectable=rejectable, amount=None)
        price = self.content_price(base_price, assay[self.metal]) - penalty
        terms = self.instrument.pricing_terms
        billed = dry.to(terms.quotation_unit.split("/", 1)[1])
        return OreSettlement(wet_tonnes=wet, dry_tonnes=dry, unit_price=price, penalty_per_dry_tonne=penalty,
                             rejectable=(), amount=Money(amount=billed.magnitude * price, currency=terms.currency))
