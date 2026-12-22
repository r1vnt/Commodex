"""Crude oil forwards: cargoes, pipeline and tank deliveries, and cash-settled crude.

A :class:`CrudeOilForward` wraps one forward contract and records how it is
fulfilled:

* **cargo**: forward :class:`~..delivery.cargo.CargoTerms` carry the
  loading month, flexible loading window and laycan, destination
  restrictions and rights, notices and quantity tolerance;
* **pipeline**: a pipeline system and delivery point, scheduled through
  the pipeline delivery ledger;
* **tank transfer**: an in-tank or tank-to-tank transfer at a terminal;
* **cash settled**: no delivery at all; the contract must settle financially.

Pricing stays in the contract's price rule. Fixed, benchmark-linked,
differential and average prices all come from :mod:`..pricing`; this module
checks that every fixing observes a declared :class:`EnergyBenchmark`
(physical assessments and futures-derived benchmarks alike, with no data
vendor assumed) and turns a contractual :class:`PricingWindow` into
quotation dates before, during or after delivery. API gravity and sulphur
differentials become signed price adjustments from supplied assay values.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from ....core.conventions.quantity.tolerances import QuantityToleranceRule
from ...specifications.identifiers import _text
from ...specifications.quality.quality_differentials import QualityDifferential
from ...spot.pricing import quality_adjustment
from ..delivery.cargo import CargoTerms
from ..exceptions import ForwardValidationError, MissingForwardInputError
from ..quantities.fixed import QuantityAmount
from ..quantities.tolerances import check_tolerance
from .common import (
    EnergyBenchmark,
    EnergyForward,
    PricingWindow,
    PricingWindowTiming,
    is_mass,
    is_volume,
)

__all__ = ["CrudeDeliveryForm", "CrudeOilForward", "crude_quality_adjustments"]


class CrudeDeliveryForm(StrEnum):
    CARGO = "cargo"
    PIPELINE = "pipeline"
    TANK_TRANSFER = "tank_transfer"
    CASH_SETTLED = "cash_settled"


def crude_quality_adjustments(rules, measurements: Mapping[str, object], quotation_unit: str):
    """Signed per-unit price adjustments from quality differentials and supplied assay values.

    Rejection limits and externally determined charges are resolved
    separately, never folded into a price adjustment.
    """
    from ....core.conventions.quality.specifications import evaluate_quality_adjustment

    adjustments = []
    for rule in rules:
        if rule.rejection or rule.charge_reference or not rule.adjustment:
            raise ForwardValidationError("Resolve rejection or external charge terms separately")
        if rule.attribute_id not in measurements:
            raise MissingForwardInputError(f"Missing assay value for {rule.attribute_id}")
        result = evaluate_quality_adjustment(rule.adjustment, measurements[rule.attribute_id])
        if result.is_multiplicative or result.adjustment_unit != quotation_unit:
            raise ForwardValidationError("Expected a signed adjustment in the contract quotation unit")
        adjustments.append(quality_adjustment(result.value, rule.attribute_id))
    return tuple(adjustments)


@dataclass(frozen=True, slots=True, kw_only=True)
class CrudeOilForward(EnergyForward):
    form: CrudeDeliveryForm
    cargo: CargoTerms | None = None
    pipeline: str | None = None
    delivery_point: str | None = None
    terminal: str | None = None
    benchmarks: tuple[EnergyBenchmark, ...] = ()
    pricing_window: PricingWindow | None = None
    api_gravity_adjustment: QualityDifferential | None = None
    sulphur_adjustment: QualityDifferential | None = None
    tolerance: QuantityToleranceRule | None = None

    def __post_init__(self):
        EnergyForward.__post_init__(self)
        object.__setattr__(self, "form", CrudeDeliveryForm(self.form))
        object.__setattr__(self, "benchmarks", tuple(self.benchmarks))
        form = self.form
        if form is CrudeDeliveryForm.CASH_SETTLED:
            if self.physical:
                raise ForwardValidationError("A cash-settled crude forward must settle financially")
            if self.cargo or self.pipeline or self.terminal or self.delivery_point:
                raise ForwardValidationError("A cash-settled crude forward has no delivery terms")
        else:
            self.require_physical(f"Crude {form.value} delivery")
        if form is CrudeDeliveryForm.CARGO:
            if not isinstance(self.cargo, CargoTerms):
                raise ForwardValidationError("A crude cargo forward needs cargo terms")
            if self.cargo.instrument_id != self.instrument.instrument_id:
                raise ForwardValidationError("The cargo terms belong to a different forward")
            if self.tolerance is not None:
                raise ForwardValidationError("A cargo's tolerance belongs in its cargo terms")
        elif self.cargo is not None:
            raise ForwardValidationError(f"Cargo terms conflict with {form.value} delivery")
        if form is CrudeDeliveryForm.PIPELINE and not (self.pipeline and self.delivery_point):
            raise ForwardValidationError("Pipeline delivery needs the pipeline and delivery point")
        if form is CrudeDeliveryForm.TANK_TRANSFER and not self.terminal:
            raise ForwardValidationError("A tank transfer needs the terminal")
        for name in ("pipeline", "delivery_point", "terminal"):
            if getattr(self, name) is not None:
                _text(getattr(self, name), name)
        if any(not isinstance(b, EnergyBenchmark) for b in self.benchmarks):
            raise ForwardValidationError("Expected energy benchmarks")
        if self.pricing_window is not None and not isinstance(self.pricing_window, PricingWindow):
            raise ForwardValidationError("Expected a pricing window")
        for rule in (self.api_gravity_adjustment, self.sulphur_adjustment):
            if rule is not None and not isinstance(rule, QualityDifferential):
                raise ForwardValidationError("Expected a quality differential specification")
        if self.tolerance is not None and not isinstance(self.tolerance, QuantityToleranceRule):
            raise ForwardValidationError("Expected a quantity tolerance rule")
        self.require_price_basis("bbl", "kg")
        self.require_quantity_unit(lambda u: is_volume(u) or is_mass(u), "a volume or mass")
        self.check_benchmarks(self.benchmarks)

    # -- descriptive views --------------------------------------------------

    @property
    def loading_month(self):
        """The cargo's agreed delivery (loading) month, or None for non-cargo forms."""
        return self.cargo.delivery_month if self.cargo else None

    @property
    def benchmark_linked(self) -> bool:
        return bool(self.fixings())

    @property
    def futures_derived(self) -> bool:
        return any(b.futures_based for b in self.benchmarks)

    # -- pricing --------------------------------------------------------------

    def pricing_dates(self, anchor_date: date) -> tuple[date, ...]:
        if self.pricing_window is None:
            raise ForwardValidationError("No contractual pricing window")
        return self.pricing_window.dates(anchor_date)

    def pricing_timing(self, anchor_date: date) -> PricingWindowTiming:
        terms = self.instrument.delivery_terms
        if self.pricing_window is None or terms.delivery_start is None or terms.delivery_end is None:
            raise ForwardValidationError("Need a pricing window and a delivery period")
        return self.pricing_window.timing(anchor_date, terms.delivery_start, terms.delivery_end)

    def quality_adjustments(self, measurements: Mapping[str, object]):
        rules = tuple(r for r in (self.api_gravity_adjustment, self.sulphur_adjustment) if r is not None)
        return crude_quality_adjustments(rules, measurements, self.instrument.pricing_terms.quotation_unit)

    # -- physical checks ------------------------------------------------------

    def check_quantity(self, actual: QuantityAmount):
        """The delivered or loaded quantity against the contractual tolerance."""
        self.require_physical("A quantity tolerance")
        if self.cargo is not None:
            return check_tolerance(self.cargo.expected_quantity, actual, self.cargo.tolerance)
        nominal = QuantityAmount(self.instrument.quantity_terms.quantity, self.quantity_unit)
        return check_tolerance(nominal, actual, self.tolerance)

    def destination_violation(self, destination: str) -> str | None:
        if self.cargo is None:
            raise ForwardValidationError("Destination restrictions apply to cargo deliveries")
        return self.cargo.destinations.violation(destination)
