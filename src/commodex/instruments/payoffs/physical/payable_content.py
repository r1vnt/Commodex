"""Payable-content concentrates payoff with moisture, payability, deduction, and TC/RC charges (Section 18.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..linear.base import apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from .base import (
    BasePhysicalPayoff,
    PhysicalElementKind,
    PhysicalPayoffElement,
    PhysicalPayoffOutcome,
)

__all__ = ("PayableContentPhysicalPayoff", "payable_grade_fraction")


def payable_grade_fraction(grade: Decimal, payability: Decimal, minimum_deduction: Decimal) -> Decimal:
    """Apply the greater of the percentage deduction and the minimum dry-grade deduction."""
    if not (0 <= grade <= 1 and 0 <= payability <= 1 and 0 <= minimum_deduction < 1):
        raise ValueError("Invalid grade, payability or minimum deduction fraction")
    return min(grade * payability, max(grade - minimum_deduction, Decimal("0")))


@dataclass(frozen=True, kw_only=True)
class PayableContentPhysicalPayoff(BasePhysicalPayoff):
    """Metals/concentrate settlement: wet -> dry -> payable metal minus TC (per dmt) and RC (per payable unit)."""

    wet_mass_key: str
    moisture_fraction_key: str
    metal_grade_key: str  # Assayed fraction of metal in dry concentrate (e.g. 0.28 for 28% Cu)
    metal_price_key: str  # Benchmark price per payable metal unit (e.g. USD/tonne Cu)
    payability_fraction: Decimal = Decimal("0.965")
    minimum_grade_deduction: Decimal = Decimal("0.01")  # e.g. 1.0% unit deduction
    treatment_charge_per_dry_unit: Decimal = Decimal("0")  # TC per dmt
    refining_charge_per_payable_unit: Decimal = Decimal("0")  # RC per payable unit

    def __post_init__(self) -> None:
        object.__setattr__(self, "wet_mass_key", _text(self.wet_mass_key, "wet_mass_key"))
        object.__setattr__(self, "moisture_fraction_key", _text(self.moisture_fraction_key, "moisture_fraction_key"))
        object.__setattr__(self, "metal_grade_key", _text(self.metal_grade_key, "metal_grade_key"))
        object.__setattr__(self, "metal_price_key", _text(self.metal_price_key, "metal_price_key"))
        object.__setattr__(self, "quantity_key", self.wet_mass_key)
        super().__post_init__()
        pf = _exact_decimal(self.payability_fraction, "payability_fraction")
        if pf <= Decimal("0") or pf > Decimal("1"):
            raise ValueError(f"payability_fraction must lie in (0, 1] (got {pf})")
        object.__setattr__(self, "payability_fraction", pf)
        mgd = _exact_decimal(self.minimum_grade_deduction, "minimum_grade_deduction")
        if mgd < Decimal("0") or mgd >= Decimal("1"):
            raise ValueError("minimum_grade_deduction must lie in [0, 1)")
        object.__setattr__(self, "minimum_grade_deduction", mgd)
        tc = _exact_decimal(self.treatment_charge_per_dry_unit, "treatment_charge_per_dry_unit")
        rc = _exact_decimal(self.refining_charge_per_payable_unit, "refining_charge_per_payable_unit")
        if tc < Decimal("0") or rc < Decimal("0"):
            raise ValueError("TC and RC charges must be >= 0")
        object.__setattr__(self, "treatment_charge_per_dry_unit", tc)
        object.__setattr__(self, "refining_charge_per_payable_unit", rc)

    def _resolve_unit_price(self, context: Any) -> tuple[Decimal | None, tuple[str, ...], tuple[str, ...]]:
        p, ok = resolve_linear_input(context, self.metal_price_key)
        if not ok or p is None:
            return None, (self.metal_price_key,), ()
        return p, (), ()

    def evaluate_physical(self, context: Any) -> PhysicalPayoffOutcome | None:
        wet, ok_w = resolve_linear_input(context, self.wet_mass_key)
        moist, ok_m = resolve_linear_input(context, self.moisture_fraction_key)
        grade, ok_g = resolve_linear_input(context, self.metal_grade_key)
        price, ok_p = resolve_linear_input(context, self.metal_price_key)
        if not all((ok_w, ok_m, ok_g, ok_p)) or wet is None or moist is None or grade is None or price is None:
            return None
        if wet < Decimal("0") or moist < Decimal("0") or moist >= Decimal("1") or grade < Decimal("0") or grade > Decimal("1"):
            raise ValueError("Invalid wet mass, moisture fraction, or metal grade")

        dry_mass = wet * (Decimal("1") - moist)
        payable_grade = payable_grade_fraction(grade, self.payability_fraction, self.minimum_grade_deduction)
        payable_qty = dry_mass * payable_grade

        gross_metal_val = payable_qty * price
        tc_total = dry_mass * self.treatment_charge_per_dry_unit
        rc_total = payable_qty * self.refining_charge_per_payable_unit

        adj_total, adj_elems, a_miss = self._resolve_adjustments(payable_qty, context)
        if a_miss:
            return None

        net_invoice = apply_rounding(gross_metal_val - tc_total - rc_total + adj_total, self.rounding, unit=self.currency)
        party_cash = net_invoice * self.side.cash_sign
        party_phys = payable_qty * self.side.physical_sign

        elements = [
            PhysicalPayoffElement(
                element_id=f"{self.payoff_id}:payable_metal",
                kind=PhysicalElementKind.COMMODITY_DELIVERY,
                description="Payable metal content delivered",
                quantity=party_phys,
                quantity_unit=self.quantity_unit,
                commodity_reference=self.commodity_reference,
            ),
            PhysicalPayoffElement(
                element_id=f"{self.payoff_id}:net_invoice",
                kind=PhysicalElementKind.CASH_PAYMENT,
                description="Net concentrate invoice after TC/RC",
                cash_amount=party_cash,
                currency=self.currency,
            ),
        ]
        if tc_total > Decimal("0") or rc_total > Decimal("0"):
            elements.append(
                PhysicalPayoffElement(
                    element_id=f"{self.payoff_id}:tc_rc",
                    kind=PhysicalElementKind.TREATMENT_REFINING_CHARGE,
                    description="Treatment and refining charges",
                    cash_amount=-(tc_total + rc_total) * self.side.cash_sign,
                    currency=self.currency,
                )
            )
        elements.extend(adj_elems)

        return PhysicalPayoffOutcome(
            side=self.side,
            commodity_reference=self.commodity_reference,
            quantity=payable_qty,
            quantity_unit=self.quantity_unit,
            unit_price=price,
            price_unit=self.price_unit or f"{self.currency}/{self.quantity_unit}",
            invoice_value=net_invoice,
            party_cash_flow=party_cash,
            party_physical_quantity=party_phys,
            currency=self.currency,
            elements=tuple(elements),
            diagnostics=(
                f"dry_mass={format(dry_mass.normalize(), 'f')}",
                f"payable_grade={format(payable_grade.normalize(), 'f')}",
                f"payable_quantity={format(payable_qty.normalize(), 'f')}",
                f"tc_total={format(tc_total.normalize(), 'f')}",
                f"rc_total={format(rc_total.normalize(), 'f')}",
            ),
        )

    def evaluate(self, context: Any) -> Any:
        from ..enums import EvaluationStatus, PayoffOutcomeType
        from ..linear.base import _extract_mode
        from ..types import PayoffResult

        eval_mode = _extract_mode(context)
        missing = []
        for k in (self.wet_mass_key, self.moisture_fraction_key, self.metal_grade_key, self.metal_price_key):
            v, ok = resolve_linear_input(context, k)
            if not ok or v is None:
                missing.append(k)
        if missing:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if len(missing) < 4 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )
        outcome = self.evaluate_physical(context)
        assert outcome is not None
        return self._outcome_to_payoff_result(outcome, eval_mode)
