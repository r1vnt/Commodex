"""Worldscale tanker freight payoff ``F = Q_cargo * FlatRate * (WS / 100)`` with overage support (Section 23.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFreightPayoff, FreightQuantityBasis

__all__ = (
    "WorldscaleRateSpec",
    "compute_worldscale_freight",
    "WorldscaleFreightPayoff",
)

_HUNDRED = Decimal("100")


@dataclass(frozen=True, slots=True, kw_only=True)
class WorldscaleRateSpec:
    """Explicit Worldscale flat rate (USD/t), WS points, and optional overage/differential terms."""

    flat_rate: Decimal  # Annual Worldscale flat rate (currency per tonne)
    worldscale_points: Decimal | None = None
    worldscale_points_key: str | None = None
    flat_rate_differential: Decimal = Decimal("0")  # Fixed per-tonne add-on NOT scaled by WS
    minimum_cargo_quantity: Decimal | None = None
    overage_rate_fraction: Decimal = Decimal("1")  # e.g. 0.50 = 50% WS rate on cargo above minimum_cargo_quantity

    def __post_init__(self) -> None:
        fr = _exact_decimal(self.flat_rate, "flat_rate")
        if fr < Decimal("0"):
            raise ValueError("flat_rate must be >= 0")
        object.__setattr__(self, "flat_rate", fr)
        if self.worldscale_points is not None:
            ws = _exact_decimal(self.worldscale_points, "worldscale_points")
            if ws < Decimal("0"):
                raise ValueError("worldscale_points must be >= 0")
            object.__setattr__(self, "worldscale_points", ws)
        if self.worldscale_points_key is not None:
            object.__setattr__(self, "worldscale_points_key", _text(self.worldscale_points_key, "worldscale_points_key"))
        if self.worldscale_points is None and self.worldscale_points_key is None:
            raise ValueError("WorldscaleRateSpec requires worldscale_points or worldscale_points_key")
        object.__setattr__(
            self, "flat_rate_differential", _exact_decimal(self.flat_rate_differential, "flat_rate_differential")
        )
        if self.minimum_cargo_quantity is not None:
            mcq = _exact_decimal(self.minimum_cargo_quantity, "minimum_cargo_quantity")
            if mcq < Decimal("0"):
                raise ValueError("minimum_cargo_quantity must be >= 0")
            object.__setattr__(self, "minimum_cargo_quantity", mcq)
        orf = _exact_decimal(self.overage_rate_fraction, "overage_rate_fraction")
        if orf < Decimal("0"):
            raise ValueError("overage_rate_fraction must be >= 0")
        object.__setattr__(self, "overage_rate_fraction", orf)


def compute_worldscale_freight(
    cargo_quantity: Decimal,
    spec: WorldscaleRateSpec,
    context: Any = None,
) -> tuple[Decimal | None, Decimal | None, tuple[str, ...]]:
    """Return ``(total_freight, resolved_ws_points, missing_keys)``."""
    q = _exact_decimal(cargo_quantity, "cargo_quantity")
    if q < Decimal("0"):
        raise ValueError("cargo_quantity cannot be negative")
    ws, ok = resolve_linear_input(
        context,
        spec.worldscale_points_key,
        static_value=None if spec.worldscale_points_key is not None else spec.worldscale_points,
        is_parameter=True,
    )
    if not ok or ws is None:
        return None, None, (spec.worldscale_points_key or "worldscale_points",)
    if ws < Decimal("0"):
        raise ValueError(f"Resolved worldscale_points cannot be negative (got {ws})")

    unit_ws_rate = spec.flat_rate * (ws / _HUNDRED)
    if spec.minimum_cargo_quantity is not None:
        base_q = max(q, spec.minimum_cargo_quantity)
        if q > spec.minimum_cargo_quantity and spec.overage_rate_fraction != Decimal("1"):
            overage_q = q - spec.minimum_cargo_quantity
            ws_freight = (
                spec.minimum_cargo_quantity * unit_ws_rate
                + overage_q * unit_ws_rate * spec.overage_rate_fraction
            )
        else:
            ws_freight = base_q * unit_ws_rate
        diff_freight = base_q * spec.flat_rate_differential
    else:
        ws_freight = q * unit_ws_rate
        diff_freight = q * spec.flat_rate_differential

    return ws_freight + diff_freight, ws, ()


@dataclass(frozen=True, kw_only=True)
class WorldscaleFreightPayoff(BaseFreightPayoff):
    """Tanker Worldscale freight payment payoff supporting flat rate, WS points, and overage tiers."""

    quantity_basis: FreightQuantityBasis = FreightQuantityBasis.WORLDSCALE
    quantity_unit: str = "t"
    worldscale_spec: WorldscaleRateSpec
    cargo_quantity: Decimal | None = None
    cargo_quantity_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.worldscale_spec, WorldscaleRateSpec):
            raise TypeError("worldscale_spec must be a WorldscaleRateSpec")
        if self.cargo_quantity is not None:
            cq = _exact_decimal(self.cargo_quantity, "cargo_quantity")
            if cq < Decimal("0"):
                raise ValueError("cargo_quantity must be >= 0")
            object.__setattr__(self, "cargo_quantity", cq)
        if self.cargo_quantity_key is not None:
            object.__setattr__(self, "cargo_quantity_key", _text(self.cargo_quantity_key, "cargo_quantity_key"))
        if self.cargo_quantity is None and self.cargo_quantity_key is None:
            raise ValueError("WorldscaleFreightPayoff requires cargo_quantity or cargo_quantity_key")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        if self.worldscale_spec.worldscale_points_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:ws_points",
                    dependency_kind="observable",
                    target_reference=self.worldscale_spec.worldscale_points_key,
                )
            )
        if self.cargo_quantity_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:cargo_quantity",
                    dependency_kind="observable",
                    target_reference=self.cargo_quantity_key,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q, ok_q = resolve_linear_input(
            context,
            self.cargo_quantity_key,
            static_value=None if self.cargo_quantity_key is not None else self.cargo_quantity,
            is_parameter=True,
        )
        if not ok_q or q is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.cargo_quantity_key or "cargo_quantity",),
            )
        amt, ws, miss = compute_worldscale_freight(q, self.worldscale_spec, context)
        if miss or amt is None or ws is None:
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
            amt * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=q * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"worldscale_points={format(ws.normalize(), 'f')}",
                f"flat_rate={format(self.worldscale_spec.flat_rate.normalize(), 'f')}",
            ),
        )
