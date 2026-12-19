"""Voyage charter freight payment payoff (per-tonne, lumpsum, or Worldscale) (Section 23.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFreightPayoff, FreightQuantityBasis
from .worldscale import WorldscaleRateSpec, compute_worldscale_freight

__all__ = (
    "VoyageFreightBasis",
    "VoyageCharterPayoff",
)


class VoyageFreightBasis(StrEnum):
    """Pricing basis of a contractual voyage charterparty freight payment."""

    PER_TONNE = "per_tonne"
    LUMPSUM = "lumpsum"
    WORLDSCALE = "worldscale"


@dataclass(frozen=True, kw_only=True)
class VoyageCharterPayoff(BaseFreightPayoff):
    """Contractually defined voyage charter freight payment with optional commission, port charges, and canal tolls."""

    quantity_basis: FreightQuantityBasis = FreightQuantityBasis.TONNES
    quantity_unit: str = "t"
    voyage_basis: VoyageFreightBasis = VoyageFreightBasis.PER_TONNE
    cargo_quantity: Decimal | None = None
    cargo_quantity_key: str | None = None
    minimum_cargo_quantity: Decimal | None = None
    freight_rate: Decimal | None = None  # USD/t for PER_TONNE
    freight_rate_key: str | None = None
    lumpsum_amount: Decimal | None = None  # Flat amount for LUMPSUM
    worldscale_spec: WorldscaleRateSpec | None = None  # Spec for WORLDSCALE
    address_commission_rate: Decimal = Decimal("0")
    extra_port_charges: Decimal = Decimal("0")
    canal_tolls: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        super().__post_init__()
        vb = (
            self.voyage_basis
            if isinstance(self.voyage_basis, VoyageFreightBasis)
            else VoyageFreightBasis(str(self.voyage_basis))
        )
        object.__setattr__(self, "voyage_basis", vb)
        if self.cargo_quantity is not None:
            cq = _exact_decimal(self.cargo_quantity, "cargo_quantity")
            if cq < Decimal("0"):
                raise ValueError("cargo_quantity must be >= 0")
            object.__setattr__(self, "cargo_quantity", cq)
        if self.cargo_quantity_key is not None:
            object.__setattr__(self, "cargo_quantity_key", _text(self.cargo_quantity_key, "cargo_quantity_key"))
        if self.minimum_cargo_quantity is not None:
            mcq = _exact_decimal(self.minimum_cargo_quantity, "minimum_cargo_quantity")
            if mcq < Decimal("0"):
                raise ValueError("minimum_cargo_quantity must be >= 0")
            object.__setattr__(self, "minimum_cargo_quantity", mcq)
        if self.freight_rate is not None:
            fr = _exact_decimal(self.freight_rate, "freight_rate")
            if fr < Decimal("0"):
                raise ValueError("freight_rate must be >= 0")
            object.__setattr__(self, "freight_rate", fr)
        if self.freight_rate_key is not None:
            object.__setattr__(self, "freight_rate_key", _text(self.freight_rate_key, "freight_rate_key"))
        if self.lumpsum_amount is not None:
            ls = _exact_decimal(self.lumpsum_amount, "lumpsum_amount")
            if ls < Decimal("0"):
                raise ValueError("lumpsum_amount must be >= 0")
            object.__setattr__(self, "lumpsum_amount", ls)

        if vb is VoyageFreightBasis.PER_TONNE:
            if self.freight_rate is None and self.freight_rate_key is None:
                raise ValueError("PER_TONNE voyage charter requires freight_rate or freight_rate_key")
            if self.cargo_quantity is None and self.cargo_quantity_key is None:
                raise ValueError("PER_TONNE voyage charter requires cargo_quantity or cargo_quantity_key")
        elif vb is VoyageFreightBasis.LUMPSUM:
            if self.lumpsum_amount is None:
                raise ValueError("LUMPSUM voyage charter requires lumpsum_amount")
        elif vb is VoyageFreightBasis.WORLDSCALE:
            if not isinstance(self.worldscale_spec, WorldscaleRateSpec):
                raise ValueError("WORLDSCALE voyage charter requires worldscale_spec")
            if self.cargo_quantity is None and self.cargo_quantity_key is None:
                raise ValueError("WORLDSCALE voyage charter requires cargo_quantity or cargo_quantity_key")

        ac = _exact_decimal(self.address_commission_rate, "address_commission_rate")
        if ac < Decimal("0") or ac >= Decimal("1"):
            raise ValueError("address_commission_rate must lie in [0, 1)")
        object.__setattr__(self, "address_commission_rate", ac)
        for attr in ("extra_port_charges", "canal_tolls"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < Decimal("0"):
                raise ValueError(f"{attr} must be >= 0")
            object.__setattr__(self, attr, v)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        if self.cargo_quantity_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:cargo_quantity",
                    dependency_kind="observable",
                    target_reference=self.cargo_quantity_key,
                )
            )
        if self.freight_rate_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:freight_rate",
                    dependency_kind="observable",
                    target_reference=self.freight_rate_key,
                )
            )
        if self.worldscale_spec is not None and self.worldscale_spec.worldscale_points_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:worldscale_points",
                    dependency_kind="observable",
                    target_reference=self.worldscale_spec.worldscale_points_key,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        billable_qty = Decimal("1")
        gross_freight: Decimal | None = None
        missing: list[str] = []

        if self.voyage_basis is VoyageFreightBasis.LUMPSUM:
            assert self.lumpsum_amount is not None
            gross_freight = self.lumpsum_amount
            if self.cargo_quantity is not None or self.cargo_quantity_key is not None:
                cq, ok_c = resolve_linear_input(
                    context,
                    self.cargo_quantity_key,
                    static_value=None if self.cargo_quantity_key is not None else self.cargo_quantity,
                    is_parameter=True,
                )
                if ok_c and cq is not None:
                    billable_qty = cq
        else:
            q, ok_q = resolve_linear_input(
                context,
                self.cargo_quantity_key,
                static_value=None if self.cargo_quantity_key is not None else self.cargo_quantity,
                is_parameter=True,
            )
            if not ok_q or q is None:
                missing.append(self.cargo_quantity_key or "cargo_quantity")
            else:
                billable_qty = max(q, self.minimum_cargo_quantity) if self.minimum_cargo_quantity is not None else q
                if self.voyage_basis is VoyageFreightBasis.PER_TONNE:
                    fr, ok_r = resolve_linear_input(
                        context,
                        self.freight_rate_key,
                        static_value=None if self.freight_rate_key is not None else self.freight_rate,
                        is_parameter=True,
                    )
                    if not ok_r or fr is None:
                        missing.append(self.freight_rate_key or "freight_rate")
                    else:
                        gross_freight = billable_qty * fr
                else:
                    assert self.worldscale_spec is not None
                    amt, _, ws_miss = compute_worldscale_freight(billable_qty, self.worldscale_spec, context)
                    if ws_miss or amt is None:
                        missing.extend(ws_miss)
                    else:
                        gross_freight = amt

        if missing or gross_freight is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
            )

        net = gross_freight * (Decimal("1") - self.address_commission_rate) + self.extra_port_charges + self.canal_tolls
        signed = apply_rounding(
            net * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=billable_qty * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"voyage_basis={self.voyage_basis.value}",
                f"gross_freight={format(gross_freight.normalize(), 'f')}",
            ),
        )
