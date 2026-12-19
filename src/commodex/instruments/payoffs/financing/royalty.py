"""Commodity royalty payoff (GORR, NSR, NPI, per-unit production, or in-kind royalty) (Section 26.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.dimensional import validate_unit_string
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFinancingPayoff

__all__ = (
    "RoyaltyBasis",
    "RoyaltyPayoff",
)

_ZERO = Decimal("0")


class RoyaltyBasis(StrEnum):
    """Contractual commodity royalty calculation basis."""

    GROSS_REVENUE = "gross_revenue"  # GORR: rate * Q * P
    NET_SMELTER_RETURN = "net_smelter_return"  # NSR: rate * max(Q * P - deductions, 0)
    NET_PROFITS_INTEREST = "net_profits_interest"  # NPI: rate * max(Q * P - opex - capex, 0)
    PER_UNIT_PRODUCTION = "per_unit_production"  # Q * per_unit_royalty_rate
    IN_KIND = "in_kind"  # Physical royalty share: rate * Q


@dataclass(frozen=True, kw_only=True)
class RoyaltyPayoff(BaseFinancingPayoff):
    """Contractually defined commodity revenue or production royalty entitlement."""

    royalty_basis: RoyaltyBasis = RoyaltyBasis.NET_SMELTER_RETURN
    production_quantity_key: str
    production_unit: str = "t"
    royalty_rate: Decimal  # Fraction in [0, 1] for revenue/NSR/NPI/in-kind, OR currency/unit for PER_UNIT_PRODUCTION
    commodity_price_key: str | None = None
    fixed_commodity_price: Decimal | None = None
    deductions_key: str | None = None  # Refining/smelting/transport/opex deductions for NSR or NPI
    fixed_deductions: Decimal = _ZERO

    def __post_init__(self) -> None:
        super().__post_init__()
        rb = self.royalty_basis if isinstance(self.royalty_basis, RoyaltyBasis) else RoyaltyBasis(str(self.royalty_basis))
        object.__setattr__(self, "royalty_basis", rb)
        object.__setattr__(self, "production_quantity_key", _text(self.production_quantity_key, "production_quantity_key"))
        pu = _text(self.production_unit, "production_unit")
        if pu.lower() not in ("toz", "troy_ounce"):
            validate_unit_string(pu)
        object.__setattr__(self, "production_unit", pu)
        rr = _exact_decimal(self.royalty_rate, "royalty_rate")
        if rr < _ZERO:
            raise ValueError("royalty_rate must be >= 0")
        if rb is not RoyaltyBasis.PER_UNIT_PRODUCTION and rr > Decimal("1"):
            raise ValueError(f"Percentage royalty_rate must lie in [0, 1] for {rb.value!r} (got {rr})")
        object.__setattr__(self, "royalty_rate", rr)
        if self.commodity_price_key is not None:
            object.__setattr__(self, "commodity_price_key", _text(self.commodity_price_key, "commodity_price_key"))
        if self.fixed_commodity_price is not None:
            object.__setattr__(
                self, "fixed_commodity_price", _exact_decimal(self.fixed_commodity_price, "fixed_commodity_price")
            )
        if rb in (RoyaltyBasis.GROSS_REVENUE, RoyaltyBasis.NET_SMELTER_RETURN, RoyaltyBasis.NET_PROFITS_INTEREST):
            if self.commodity_price_key is None and self.fixed_commodity_price is None:
                raise ValueError(f"RoyaltyBasis {rb.value!r} requires commodity_price_key or fixed_commodity_price")
        if self.deductions_key is not None:
            object.__setattr__(self, "deductions_key", _text(self.deductions_key, "deductions_key"))
        fd = _exact_decimal(self.fixed_deductions, "fixed_deductions")
        if fd < _ZERO:
            raise ValueError("fixed_deductions must be >= 0")
        object.__setattr__(self, "fixed_deductions", fd)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:production",
                dependency_kind="production_observable",
                target_reference=self.production_quantity_key,
            )
        ]
        if self.commodity_price_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:price",
                    dependency_kind="observable",
                    target_reference=self.commodity_price_key,
                )
            )
        if self.deductions_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:deductions",
                    dependency_kind="observable",
                    target_reference=self.deductions_key,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q, ok_q = resolve_linear_input(context, self.production_quantity_key)
        if not ok_q or q is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.QUANTITY
                if self.royalty_basis is RoyaltyBasis.IN_KIND
                else PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.production_quantity_key,),
            )

        if self.royalty_basis is RoyaltyBasis.IN_KIND:
            phys_qty = q * self.royalty_rate * self.contract_multiplier * self.position_side.sign
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.QUANTITY,
                mode=eval_mode,
                value=None,
                quantity=phys_qty,
                unit=self.production_unit,
                currency=self.currency,
                diagnostics=(f"royalty_basis={self.royalty_basis.value}",),
            )

        if self.royalty_basis is RoyaltyBasis.PER_UNIT_PRODUCTION:
            amt = q * self.royalty_rate
        else:
            px, ok_p = resolve_linear_input(
                context,
                self.commodity_price_key,
                static_value=None if self.commodity_price_key is not None else self.fixed_commodity_price,
                is_parameter=True,
            )
            ded, ok_d = resolve_linear_input(
                context,
                self.deductions_key,
                static_value=None if self.deductions_key is not None else self.fixed_deductions,
                is_parameter=True,
            )
            miss = [
                *([] if (ok_p and px is not None) else [self.commodity_price_key or "commodity_price"]),
                *([] if (ok_d and ded is not None) else [self.deductions_key or "deductions"]),
            ]
            if miss or px is None or ded is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.UNRESOLVED,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=tuple(miss),
                )
            gross_rev = q * px
            base_rev = gross_rev if self.royalty_basis is RoyaltyBasis.GROSS_REVENUE else max(gross_rev - ded, _ZERO)
            amt = base_rev * self.royalty_rate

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
            diagnostics=(f"royalty_basis={self.royalty_basis.value}",),
        )
