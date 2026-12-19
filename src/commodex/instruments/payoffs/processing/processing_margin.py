"""Generic multi-input / multi-output commodity processing margin payoff (Section 22.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseProcessingPayoff, ProcessStreamSpec
from .byproduct import ByproductSpec, evaluate_byproducts
from .conversion import ConversionFlows, compute_conversion_flows
from .coproduct import CoproductSpec, evaluate_coproducts
from .emissions_adjustment import EmissionsAdjustmentSpec, evaluate_emissions_cost
from .yield_adjustment import YieldAdjustmentSpec, resolve_effective_yield

__all__ = (
    "ProcessingMarginBreakdown",
    "ProcessingMarginPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ProcessingMarginBreakdown:
    """Explicit itemized economic breakdown of a generic commodity conversion process."""

    run_quantity: Decimal
    run_unit: str
    effective_yield: Decimal
    flows: ConversionFlows
    output_revenue: Decimal
    coproduct_revenue: Decimal
    byproduct_net: Decimal
    input_cost: Decimal
    emissions_cost: Decimal
    variable_operating_cost: Decimal
    fixed_operating_cost: Decimal
    net_margin: Decimal
    currency: str


@dataclass(frozen=True, kw_only=True)
class ProcessingMarginPayoff(BaseProcessingPayoff):
    """Generic input-output processing margin covering refineries, power, gas, crush, smelting, H2, and biofuels.

    Computes:
    ``Margin = OutputRev + CoproductRev + ByproductNet - InputCost - EmissionsCost - VarOpex - FixedOpex``
    for an externally supplied ``run_quantity`` (never performs dispatch optimisation or process simulation).
    """

    input_streams: tuple[ProcessStreamSpec, ...]
    output_streams: tuple[ProcessStreamSpec, ...]
    coproducts: tuple[CoproductSpec, ...] = ()
    byproducts: tuple[ByproductSpec, ...] = ()
    yield_adjustment: YieldAdjustmentSpec | None = None
    emissions_spec: EmissionsAdjustmentSpec | None = None
    variable_operating_cost_per_unit: Decimal = Decimal("0")
    fixed_operating_cost: Decimal = Decimal("0")
    optional_run_floor_zero: bool = False  # If True, evaluates max(variable_margin, 0) - fixed_operating_cost

    def __post_init__(self) -> None:
        super().__post_init__()
        ins = tuple(self.input_streams)
        outs = tuple(self.output_streams)
        if not ins:
            raise ValueError("ProcessingMarginPayoff requires at least one input_stream")
        if not outs:
            raise ValueError("ProcessingMarginPayoff requires at least one output_stream")
        for s in (*ins, *outs):
            if not isinstance(s, ProcessStreamSpec):
                raise TypeError("All input_streams and output_streams must be ProcessStreamSpec instances")
        object.__setattr__(self, "input_streams", ins)
        object.__setattr__(self, "output_streams", outs)
        object.__setattr__(self, "coproducts", tuple(self.coproducts))
        object.__setattr__(self, "byproducts", tuple(self.byproducts))
        vc = _exact_decimal(self.variable_operating_cost_per_unit, "variable_operating_cost_per_unit")
        fc = _exact_decimal(self.fixed_operating_cost, "fixed_operating_cost")
        if vc < Decimal("0") or fc < Decimal("0"):
            raise ValueError("Operating costs must be >= 0")
        object.__setattr__(self, "variable_operating_cost_per_unit", vc)
        object.__setattr__(self, "fixed_operating_cost", fc)

    def get_underlying_references(self) -> tuple[str, ...]:
        refs: list[str] = []
        for s in (*self.input_streams, *self.output_streams):
            if s.price_key is not None:
                refs.append(s.price_key)
        for cp in self.coproducts:
            if cp.stream.price_key is not None:
                refs.append(cp.stream.price_key)
        for bp in self.byproducts:
            if bp.stream.price_key is not None:
                refs.append(bp.stream.price_key)
        if self.emissions_spec is not None and self.emissions_spec.carbon_price_key is not None:
            refs.append(self.emissions_spec.carbon_price_key)
        return tuple(dict.fromkeys(refs))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:obs:{ref}",
                dependency_kind="observable",
                target_reference=ref,
            )
            for ref in self.get_underlying_references()
        )

    def evaluate_breakdown(self, context: Any) -> tuple[ProcessingMarginBreakdown | None, tuple[str, ...]]:
        rq, q_miss = self._resolve_run_quantity(context)
        ym, y_miss = resolve_effective_yield(self.yield_adjustment, context)
        missing: list[str] = [*q_miss, *y_miss]

        in_cost = Decimal("0")
        for s in self.input_streams:
            px, pm = s.resolve_price(context)
            if pm or px is None:
                missing.extend(pm)
            elif rq is not None:
                in_cost += rq * s.ratio_per_run_unit * px

        out_rev = Decimal("0")
        for s in self.output_streams:
            px, pm = s.resolve_price(context)
            if pm or px is None:
                missing.extend(pm)
            elif rq is not None and ym is not None:
                out_rev += rq * s.ratio_per_run_unit * ym * px

        cop_rev = Decimal("0")
        if self.coproducts and rq is not None and ym is not None:
            cv, _, cm = evaluate_coproducts(rq, self.coproducts, context, yield_multiplier=ym)
            if cm or cv is None:
                missing.extend(cm)
            else:
                cop_rev = cv

        byp_net = Decimal("0")
        if self.byproducts and rq is not None and ym is not None:
            bv, _, bm = evaluate_byproducts(rq, self.byproducts, context, yield_multiplier=ym)
            if bm or bv is None:
                missing.extend(bm)
            else:
                byp_net = bv

        em_cost = Decimal("0")
        if self.emissions_spec is not None and rq is not None:
            ev, _, em_miss = evaluate_emissions_cost(rq, self.emissions_spec, context)
            if em_miss or ev is None:
                missing.extend(em_miss)
            else:
                em_cost = ev

        if missing or rq is None or ym is None:
            return None, tuple(dict.fromkeys(missing))

        var_opex = rq * self.variable_operating_cost_per_unit
        gross_var = out_rev + cop_rev + byp_net - in_cost - em_cost - var_opex
        if self.optional_run_floor_zero:
            gross_var = max(gross_var, Decimal("0"))
        net_margin = gross_var - self.fixed_operating_cost
        flows = compute_conversion_flows(rq, self.run_unit, self.input_streams, self.output_streams, yield_multiplier=ym)

        return (
            ProcessingMarginBreakdown(
                run_quantity=rq,
                run_unit=self.run_unit,
                effective_yield=ym,
                flows=flows,
                output_revenue=out_rev,
                coproduct_revenue=cop_rev,
                byproduct_net=byp_net,
                input_cost=in_cost,
                emissions_cost=em_cost,
                variable_operating_cost=var_opex,
                fixed_operating_cost=self.fixed_operating_cost,
                net_margin=net_margin,
                currency=self.currency,
            ),
            (),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        bd, miss = self.evaluate_breakdown(context)
        if miss or bd is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=miss,
            )

        signed = apply_rounding(
            bd.net_margin * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=bd.run_quantity * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"process_category={self.process_category.value}",
                f"output_revenue={format(bd.output_revenue.normalize(), 'f')}",
                f"coproduct_revenue={format(bd.coproduct_revenue.normalize(), 'f')}",
                f"byproduct_net={format(bd.byproduct_net.normalize(), 'f')}",
                f"input_cost={format(bd.input_cost.normalize(), 'f')}",
                f"emissions_cost={format(bd.emissions_cost.normalize(), 'f')}",
                f"net_margin={format(bd.net_margin.normalize(), 'f')}",
            ),
        )
