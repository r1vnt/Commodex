"""Cargo shortfall / ocean outturn-loss claim payoff with transit loss allowance (Section 23.1)."""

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

__all__ = (
    "TransitAllowanceMode",
    "CargoShortfallPayoff",
)

_ZERO = Decimal("0")


class TransitAllowanceMode(StrEnum):
    """Treatment of contractual ocean transit loss tolerance (e.g. 0.5% customary allowance)."""

    DEDUCTIBLE = "deductible"  # Claimable = max(shortage - allowance, 0)
    FRANCHISE = "franchise"  # If shortage > allowance, full shortage is claimable; else 0


@dataclass(frozen=True, kw_only=True)
class CargoShortfallPayoff(BaseFreightPayoff):
    """Outturn cargo shortage claim against Bill of Lading quantity net of transit loss allowance."""

    quantity_basis: FreightQuantityBasis = FreightQuantityBasis.TONNES
    quantity_unit: str = "t"
    bill_of_lading_quantity_key: str
    outturn_quantity_key: str
    cargo_price_key: str | None = None
    fixed_cargo_price: Decimal | None = None
    transit_loss_allowance_fraction: Decimal = _ZERO  # e.g. 0.005 = 0.5% customary loss tolerance
    allowance_mode: TransitAllowanceMode = TransitAllowanceMode.DEDUCTIBLE

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(
            self, "bill_of_lading_quantity_key", _text(self.bill_of_lading_quantity_key, "bill_of_lading_quantity_key")
        )
        object.__setattr__(self, "outturn_quantity_key", _text(self.outturn_quantity_key, "outturn_quantity_key"))
        if self.cargo_price_key is not None:
            object.__setattr__(self, "cargo_price_key", _text(self.cargo_price_key, "cargo_price_key"))
        if self.fixed_cargo_price is not None:
            fcp = _exact_decimal(self.fixed_cargo_price, "fixed_cargo_price")
            if fcp < _ZERO:
                raise ValueError("fixed_cargo_price must be >= 0")
            object.__setattr__(self, "fixed_cargo_price", fcp)
        if self.cargo_price_key is None and self.fixed_cargo_price is None:
            raise ValueError("CargoShortfallPayoff requires cargo_price_key or fixed_cargo_price")
        tla = _exact_decimal(self.transit_loss_allowance_fraction, "transit_loss_allowance_fraction")
        if tla < _ZERO or tla >= Decimal("1"):
            raise ValueError("transit_loss_allowance_fraction must lie in [0, 1)")
        object.__setattr__(self, "transit_loss_allowance_fraction", tla)
        am = (
            self.allowance_mode
            if isinstance(self.allowance_mode, TransitAllowanceMode)
            else TransitAllowanceMode(str(self.allowance_mode))
        )
        object.__setattr__(self, "allowance_mode", am)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:bol_quantity",
                dependency_kind="logistics_observable",
                target_reference=self.bill_of_lading_quantity_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:outturn_quantity",
                dependency_kind="logistics_observable",
                target_reference=self.outturn_quantity_key,
            ),
        ]
        if self.cargo_price_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:cargo_price",
                    dependency_kind="observable",
                    target_reference=self.cargo_price_key,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q_bol, ok_b = resolve_linear_input(context, self.bill_of_lading_quantity_key)
        q_out, ok_o = resolve_linear_input(context, self.outturn_quantity_key)
        px, ok_p = resolve_linear_input(
            context,
            self.cargo_price_key,
            static_value=None if self.cargo_price_key is not None else self.fixed_cargo_price,
            is_parameter=True,
        )
        missing = [
            *([] if (ok_b and q_bol is not None) else [self.bill_of_lading_quantity_key]),
            *([] if (ok_o and q_out is not None) else [self.outturn_quantity_key]),
            *([] if (ok_p and px is not None) else [self.cargo_price_key or "cargo_price"]),
        ]
        if missing or q_bol is None or q_out is None or px is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if (q_bol is not None or q_out is not None) else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )
        if q_bol < _ZERO or q_out < _ZERO:
            raise ValueError("Bill of lading and outturn quantities cannot be negative")

        shortage = max(q_bol - q_out, _ZERO)
        allowance = q_bol * self.transit_loss_allowance_fraction
        if self.allowance_mode is TransitAllowanceMode.DEDUCTIBLE:
            claimable = max(shortage - allowance, _ZERO)
        else:
            claimable = shortage if shortage > allowance else _ZERO

        amt = claimable * px
        signed = apply_rounding(
            amt * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=claimable * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"gross_shortage={format(shortage.normalize(), 'f')}",
                f"allowance={format(allowance.normalize(), 'f')}",
                f"claimable_shortfall={format(claimable.normalize(), 'f')}",
            ),
        )
