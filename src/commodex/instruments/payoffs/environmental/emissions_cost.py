"""Emissions cost ``C_CO2 = E * P_CO2`` and carbon-linked physical supply payoffs (Section 25.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...observables.environmental.emissions import EmissionsObservation
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseEnvironmentalPayoff, resolve_environmental_object

__all__ = (
    "compute_emissions_cost",
    "EmissionsCostPayoff",
    "CarbonLinkedSupplyPayoff",
)

_ZERO = Decimal("0")


def compute_emissions_cost(
    emissions_quantity: Decimal,
    carbon_price: Decimal,
    *,
    free_allocation_quantity: Decimal = _ZERO,
    free_allocation_fraction: Decimal = _ZERO,
) -> tuple[Decimal, Decimal]:
    """Compute ``(cost, net_chargeable_emissions)`` for ``C_CO2 = E_net * P_CO2``."""
    e = _exact_decimal(emissions_quantity, "emissions_quantity")
    p = _exact_decimal(carbon_price, "carbon_price")
    fq = _exact_decimal(free_allocation_quantity, "free_allocation_quantity")
    ff = _exact_decimal(free_allocation_fraction, "free_allocation_fraction")
    if e < _ZERO or fq < _ZERO:
        raise ValueError("emissions_quantity and free_allocation_quantity must be >= 0")
    if ff < _ZERO or ff > Decimal("1"):
        raise ValueError("free_allocation_fraction must lie in [0, 1]")
    net_e = max(e * (Decimal("1") - ff) - fq, _ZERO)
    return net_e * p, net_e


@dataclass(frozen=True, kw_only=True)
class EmissionsCostPayoff(BaseEnvironmentalPayoff):
    """Emissions compliance cost ``C_CO2 = E * P_CO2`` using externally supplied emissions or emissions factor."""

    carbon_price_key: str | None = None
    fixed_carbon_price: Decimal | None = None
    # Mode A: direct emissions quantity (scalar or EmissionsObservation)
    emissions_quantity: Decimal | None = None
    emissions_quantity_key: str | None = None
    # Mode B: physical activity quantity * externally supplied emissions factor (never hardcoded)
    activity_quantity_key: str | None = None
    emissions_factor: Decimal | None = None
    emissions_factor_key: str | None = None
    free_allocation_quantity: Decimal = _ZERO
    free_allocation_fraction: Decimal = _ZERO

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.carbon_price_key is not None:
            object.__setattr__(self, "carbon_price_key", _text(self.carbon_price_key, "carbon_price_key"))
        if self.fixed_carbon_price is not None:
            object.__setattr__(self, "fixed_carbon_price", _exact_decimal(self.fixed_carbon_price, "fixed_carbon_price"))
        if self.carbon_price_key is None and self.fixed_carbon_price is None:
            raise ValueError("EmissionsCostPayoff requires carbon_price_key or fixed_carbon_price")

        if self.emissions_quantity is not None:
            eq = _exact_decimal(self.emissions_quantity, "emissions_quantity")
            if eq < _ZERO:
                raise ValueError("emissions_quantity must be >= 0")
            object.__setattr__(self, "emissions_quantity", eq)
        if self.emissions_quantity_key is not None:
            object.__setattr__(self, "emissions_quantity_key", _text(self.emissions_quantity_key, "emissions_quantity_key"))
        if self.activity_quantity_key is not None:
            object.__setattr__(self, "activity_quantity_key", _text(self.activity_quantity_key, "activity_quantity_key"))
        if self.emissions_factor is not None:
            ef = _exact_decimal(self.emissions_factor, "emissions_factor")
            if ef < _ZERO:
                raise ValueError("emissions_factor must be >= 0")
            object.__setattr__(self, "emissions_factor", ef)
        if self.emissions_factor_key is not None:
            object.__setattr__(self, "emissions_factor_key", _text(self.emissions_factor_key, "emissions_factor_key"))

        has_direct = self.emissions_quantity is not None or self.emissions_quantity_key is not None
        has_activity = self.activity_quantity_key is not None and (
            self.emissions_factor is not None or self.emissions_factor_key is not None
        )
        if not has_direct and not has_activity:
            raise ValueError(
                "EmissionsCostPayoff requires emissions_quantity/emissions_quantity_key OR "
                "activity_quantity_key with externally supplied emissions_factor/emissions_factor_key"
            )

        fq = _exact_decimal(self.free_allocation_quantity, "free_allocation_quantity")
        ff = _exact_decimal(self.free_allocation_fraction, "free_allocation_fraction")
        if fq < _ZERO or ff < _ZERO or ff > Decimal("1"):
            raise ValueError("Invalid free allocation parameters")
        object.__setattr__(self, "free_allocation_quantity", fq)
        object.__setattr__(self, "free_allocation_fraction", ff)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for name, key in (
            ("carbon_price", self.carbon_price_key),
            ("emissions_quantity", self.emissions_quantity_key),
            ("activity_quantity", self.activity_quantity_key),
            ("emissions_factor", self.emissions_factor_key),
        ):
            if key is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{name}",
                        dependency_kind="environmental_observable",
                        target_reference=key,
                    )
                )
        return tuple(deps)

    def _resolve_emissions(self, context: Any) -> tuple[Decimal | None, list[str]]:
        if self.emissions_quantity is not None or self.emissions_quantity_key is not None:
            if self.emissions_quantity_key is not None:
                raw, ok = resolve_environmental_object(context, self.emissions_quantity_key)
                if ok and isinstance(raw, EmissionsObservation):
                    return raw.quantity, []
                val, ok_v = resolve_linear_input(context, self.emissions_quantity_key)
                if ok_v and val is not None:
                    return val, []
                return None, [self.emissions_quantity_key]
            assert self.emissions_quantity is not None
            return self.emissions_quantity, []

        assert self.activity_quantity_key is not None
        act, ok_a = resolve_linear_input(context, self.activity_quantity_key)
        ef, ok_f = resolve_linear_input(
            context,
            self.emissions_factor_key,
            static_value=None if self.emissions_factor_key is not None else self.emissions_factor,
            is_parameter=True,
        )
        miss = [
            *([] if (ok_a and act is not None) else [self.activity_quantity_key]),
            *([] if (ok_f and ef is not None) else [self.emissions_factor_key or "emissions_factor"]),
        ]
        if miss or act is None or ef is None:
            return None, miss
        return act * ef, []

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        em_q, miss = self._resolve_emissions(context)
        px, ok_p = resolve_linear_input(
            context,
            self.carbon_price_key,
            static_value=None if self.carbon_price_key is not None else self.fixed_carbon_price,
            is_parameter=True,
        )
        if not ok_p or px is None:
            miss.append(self.carbon_price_key or "carbon_price")

        if miss or em_q is None or px is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(miss)),
            )

        cost, net_e = compute_emissions_cost(
            em_q,
            px,
            free_allocation_quantity=self.free_allocation_quantity,
            free_allocation_fraction=self.free_allocation_fraction,
        )
        signed = apply_rounding(
            cost * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=net_e * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"gross_emissions={format(em_q.normalize(), 'f')}",
                f"net_emissions={format(net_e.normalize(), 'f')}",
            ),
        )


@dataclass(frozen=True, kw_only=True)
class CarbonLinkedSupplyPayoff(BaseEnvironmentalPayoff):
    """Physical commodity supply payment incorporating explicit carbon-cost pass-through."""

    commodity_quantity_key: str
    commodity_price_key: str | None = None
    fixed_commodity_price: Decimal | None = None
    emissions_factor: Decimal | None = None  # Externally supplied tCO2e per commodity unit
    emissions_factor_key: str | None = None
    carbon_price_key: str | None = None
    fixed_carbon_price: Decimal | None = None
    carbon_pass_through_fraction: Decimal = Decimal("1")  # Fraction of carbon cost passed into invoice

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "commodity_quantity_key", _text(self.commodity_quantity_key, "commodity_quantity_key"))
        if self.commodity_price_key is not None:
            object.__setattr__(self, "commodity_price_key", _text(self.commodity_price_key, "commodity_price_key"))
        if self.fixed_commodity_price is not None:
            object.__setattr__(
                self, "fixed_commodity_price", _exact_decimal(self.fixed_commodity_price, "fixed_commodity_price")
            )
        if self.commodity_price_key is None and self.fixed_commodity_price is None:
            raise ValueError("CarbonLinkedSupplyPayoff requires commodity_price_key or fixed_commodity_price")
        if self.emissions_factor is not None:
            ef = _exact_decimal(self.emissions_factor, "emissions_factor")
            if ef < _ZERO:
                raise ValueError("emissions_factor must be >= 0")
            object.__setattr__(self, "emissions_factor", ef)
        if self.emissions_factor_key is not None:
            object.__setattr__(self, "emissions_factor_key", _text(self.emissions_factor_key, "emissions_factor_key"))
        if self.emissions_factor is None and self.emissions_factor_key is None:
            raise ValueError("CarbonLinkedSupplyPayoff requires externally supplied emissions_factor or emissions_factor_key")
        if self.carbon_price_key is not None:
            object.__setattr__(self, "carbon_price_key", _text(self.carbon_price_key, "carbon_price_key"))
        if self.fixed_carbon_price is not None:
            object.__setattr__(self, "fixed_carbon_price", _exact_decimal(self.fixed_carbon_price, "fixed_carbon_price"))
        if self.carbon_price_key is None and self.fixed_carbon_price is None:
            raise ValueError("CarbonLinkedSupplyPayoff requires carbon_price_key or fixed_carbon_price")
        pt = _exact_decimal(self.carbon_pass_through_fraction, "carbon_pass_through_fraction")
        if pt < _ZERO or pt > Decimal("1"):
            raise ValueError("carbon_pass_through_fraction must lie in [0, 1]")
        object.__setattr__(self, "carbon_pass_through_fraction", pt)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q, ok_q = resolve_linear_input(context, self.commodity_quantity_key)
        p_comm, ok_pc = resolve_linear_input(
            context,
            self.commodity_price_key,
            static_value=None if self.commodity_price_key is not None else self.fixed_commodity_price,
            is_parameter=True,
        )
        ef, ok_ef = resolve_linear_input(
            context,
            self.emissions_factor_key,
            static_value=None if self.emissions_factor_key is not None else self.emissions_factor,
            is_parameter=True,
        )
        p_co2, ok_co2 = resolve_linear_input(
            context,
            self.carbon_price_key,
            static_value=None if self.carbon_price_key is not None else self.fixed_carbon_price,
            is_parameter=True,
        )
        missing = [
            *([] if (ok_q and q is not None) else [self.commodity_quantity_key]),
            *([] if (ok_pc and p_comm is not None) else [self.commodity_price_key or "commodity_price"]),
            *([] if (ok_ef and ef is not None) else [self.emissions_factor_key or "emissions_factor"]),
            *([] if (ok_co2 and p_co2 is not None) else [self.carbon_price_key or "carbon_price"]),
        ]
        if missing or q is None or p_comm is None or ef is None or p_co2 is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        comm_leg = q * p_comm
        carbon_leg = q * ef * p_co2 * self.carbon_pass_through_fraction
        total = comm_leg + carbon_leg
        signed = apply_rounding(
            total * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.COMPOSITE,
            mode=eval_mode,
            value=signed,
            quantity=q * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"commodity_amount={format(comm_leg.normalize(), 'f')}",
                f"carbon_passthrough_amount={format(carbon_leg.normalize(), 'f')}",
            ),
        )
