"""Dry-basis multi-metal settlement. All grades and moisture are fractions, not percent points."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ....core.units import Q_
from ....core.units.assays.base import ConcentrateSettlement, ImpurityPenalty
from ....core.units.assays.metals.concentrates import MultiMetalConcentrateAssay
from ....core.units.composition import ElementComposition
from ...cashflows.money import _exact_decimal
from ...payoffs.physical.payable_content import payable_grade_fraction
from ...specifications.identifiers import _text
from ..exceptions import MissingSpotInputError, SpotValidationError
from .common import MetalSpot, fraction, positive


class AssayStage(StrEnum):
    PROVISIONAL = "provisional"
    FINAL = "final"


class DeductionRule(StrEnum):
    MINIMUM = "minimum"
    BEFORE_PAYABILITY = "before_payability"


@dataclass(frozen=True, slots=True, kw_only=True)
class ConcentrateAssay:
    assay_id: str
    lot_id: str
    stage: AssayStage
    moisture_fraction: Decimal
    composition: ElementComposition
    supersedes: str | None = None

    def __post_init__(self):
        for field in ("assay_id", "lot_id", "supersedes"):
            if field != "supersedes" or self.supersedes is not None:
                object.__setattr__(self, field, _text(getattr(self, field), field))
        if self.assay_id == self.supersedes:
            raise SpotValidationError("An assay cannot supersede itself")
        object.__setattr__(self, "stage", AssayStage(self.stage))
        moisture = fraction(self.moisture_fraction, "moisture")
        if moisture == 1 or not isinstance(self.composition, ElementComposition):
            raise SpotValidationError("Expected dry matter and a measured composition")
        object.__setattr__(self, "moisture_fraction", moisture)


def _charge(value, name):
    amount = _exact_decimal(value, name)
    if amount < 0:
        raise SpotValidationError(f"{name} cannot be negative")
    return amount


@dataclass(frozen=True, slots=True, kw_only=True)
class PayableComponent:
    """Each priced component, including by-products, has its own dry-feed grade terms."""

    component: str
    payable_fraction: Decimal
    deduction_fraction: Decimal = Decimal(0)
    deduction_rule: DeductionRule = DeductionRule.MINIMUM
    threshold_fraction: Decimal = Decimal(0)
    refining_charge_per_payable_tonne: Decimal = Decimal(0)

    def __post_init__(self):
        object.__setattr__(self, "component", _text(self.component, "component"))
        object.__setattr__(self, "deduction_rule", DeductionRule(self.deduction_rule))
        for name in ("payable_fraction", "deduction_fraction", "threshold_fraction"):
            object.__setattr__(self, name, fraction(getattr(self, name), name))
        if self.deduction_fraction == 1:
            raise SpotValidationError("Grade deduction must be below one")
        object.__setattr__(self, "refining_charge_per_payable_tonne",
                           _charge(self.refining_charge_per_payable_tonne, "refining charge"))

    def factors(self, grade):
        """Return Core's absolute grade deduction followed by its payable factor."""
        if grade < self.threshold_fraction:
            return Decimal(0), Decimal(0)
        if self.deduction_rule == DeductionRule.BEFORE_PAYABILITY:
            return self.deduction_fraction, self.payable_fraction
        payable = payable_grade_fraction(grade, self.payable_fraction, self.deduction_fraction)
        return grade - payable, Decimal(1)


@dataclass(frozen=True, slots=True)
class ConcentrateResult:
    assay: ConcentrateAssay
    wet_tonnes: Decimal
    dry_tonnes: Decimal
    settlement: ConcentrateSettlement


@dataclass(frozen=True, slots=True, kw_only=True)
class ConcentrateSpot(MetalSpot):
    """Amounts per metric tonne use the quotation currency. Prices are supplied Core quantities."""

    lot_id: str
    components: tuple[PayableComponent, ...]
    treatment_charge_per_dry_tonne: Decimal = Decimal(0)
    impurity_penalties: tuple[ImpurityPenalty, ...] = ()

    def __post_init__(self):
        MetalSpot.__post_init__(self)
        object.__setattr__(self, "lot_id", _text(self.lot_id, "lot"))
        components = tuple(self.components)
        penalties = tuple(self.impurity_penalties)
        if not components or not all(isinstance(c, PayableComponent) for c in components):
            raise SpotValidationError("Supply payable metal terms")
        if len({c.component for c in components}) != len(components):
            raise SpotValidationError("Duplicate payable component")
        if not all(isinstance(p, ImpurityPenalty) for p in penalties):
            raise TypeError("Expected Core impurity penalties")
        object.__setattr__(self, "components", components)
        object.__setattr__(self, "impurity_penalties", penalties)
        object.__setattr__(self, "treatment_charge_per_dry_tonne",
                           _charge(self.treatment_charge_per_dry_tonne, "treatment charge"))

    def material(self, assay: ConcentrateAssay):
        if assay.lot_id != self.lot_id:
            raise SpotValidationError("Wrong concentrate lot")
        grades = assay.composition.mass_fractions
        required = {c.component for c in self.components} | {p.component for p in self.impurity_penalties}
        if missing := required - grades.keys():
            raise MissingSpotInputError(f"Missing assay components {sorted(missing)}")
        factors = {c.component: c.factors(grades[c.component]) for c in self.components}
        return MultiMetalConcentrateAssay(
            name=assay.assay_id, composition=assay.composition, moisture_fraction=assay.moisture_fraction,
            recovery_fractions={k: Decimal(1) for k in factors},
            deduction_fractions={k: v[0] for k, v in factors.items()},
            payable_fractions={k: v[1] for k, v in factors.items()},
        )

    def settle(self, assay: ConcentrateAssay, *, wet_tonnes, prices, provisional=False):
        if type(provisional) is not bool or provisional != (assay.stage == AssayStage.PROVISIONAL):
            raise SpotValidationError("Assay stage must match the requested settlement")
        material = self.material(assay)
        wet = positive(wet_tonnes, "wet tonnes")
        dry = material.wet_to_dry_mass(Q_(wet, "wmt"))
        currency = self.instrument.pricing_terms.currency
        rate = f"{currency}/metric_ton"
        if missing := {c.component for c in self.components} - prices.keys():
            raise MissingSpotInputError(f"Missing metal prices {sorted(missing)}")
        settlement = material.settle(
            dry, prices, currency=currency,
            treatment_charge=Q_(self.treatment_charge_per_dry_tonne, rate),
            refining_charges={c.component: Q_(c.refining_charge_per_payable_tonne, rate) for c in self.components},
            impurity_penalties=self.impurity_penalties,
        )
        return ConcentrateResult(assay, wet, dry.to("metric_ton").magnitude, settlement)
