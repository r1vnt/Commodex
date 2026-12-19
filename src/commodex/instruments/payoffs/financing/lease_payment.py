"""Metal / commodity lease payoff — physical repayment and leasing charge (Section 26.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.dimensional import validate_unit_string
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFinancingPayoff, resolve_accrual_fraction, resolve_rate_decimal

__all__ = (
    "LeaseSettlementBasis",
    "MetalLeasePayoff",
)

_ZERO = Decimal("0")


class LeaseSettlementBasis(StrEnum):
    """How the lease fee is settled (cash-monetised at reference metal price vs in-kind metal ounces/tonnes)."""

    CASH = "cash"  # Lease fee monetised in currency: Q * P_ref * r_lease * alpha
    IN_KIND = "in_kind"  # Lease fee settled in physical commodity: Q * r_lease * alpha
    COMPOSITE = "composite"  # Physical return of Q commodity + cash lease fee Q * P_ref * r_lease * alpha


@dataclass(frozen=True, kw_only=True)
class MetalLeasePayoff(BaseFinancingPayoff):
    """Commodity / precious metal lease combining physical commodity return and lease-rate accrual."""

    commodity_unit: str = "troy_ounce"
    settlement_basis: LeaseSettlementBasis = LeaseSettlementBasis.COMPOSITE
    leased_quantity: Decimal | None = None
    leased_quantity_key: str | None = None
    lease_rate: Decimal | None = None
    lease_rate_key: str | None = None
    reference_price: Decimal | None = None
    reference_price_key: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    accrual_fraction: Decimal | None = None
    include_principal_return: bool = True

    def __post_init__(self) -> None:
        super().__post_init__()
        cu = _text(self.commodity_unit, "commodity_unit")
        if cu.lower() not in ("toz", "troy_ounce"):
            validate_unit_string(cu)
        object.__setattr__(self, "commodity_unit", cu)
        sb = (
            self.settlement_basis
            if isinstance(self.settlement_basis, LeaseSettlementBasis)
            else LeaseSettlementBasis(str(self.settlement_basis))
        )
        object.__setattr__(self, "settlement_basis", sb)
        if self.leased_quantity is not None:
            q = _exact_decimal(self.leased_quantity, "leased_quantity")
            if q < _ZERO:
                raise ValueError("leased_quantity must be >= 0")
            object.__setattr__(self, "leased_quantity", q)
        if self.leased_quantity_key is not None:
            object.__setattr__(self, "leased_quantity_key", _text(self.leased_quantity_key, "leased_quantity_key"))
        if self.leased_quantity is None and self.leased_quantity_key is None:
            raise ValueError("MetalLeasePayoff requires leased_quantity or leased_quantity_key")
        if self.lease_rate is not None:
            object.__setattr__(self, "lease_rate", _exact_decimal(self.lease_rate, "lease_rate"))
        if self.lease_rate_key is not None:
            object.__setattr__(self, "lease_rate_key", _text(self.lease_rate_key, "lease_rate_key"))
        if self.lease_rate is None and self.lease_rate_key is None:
            raise ValueError("MetalLeasePayoff requires lease_rate or lease_rate_key")
        if self.reference_price is not None:
            object.__setattr__(self, "reference_price", _exact_decimal(self.reference_price, "reference_price"))
        if self.reference_price_key is not None:
            object.__setattr__(self, "reference_price_key", _text(self.reference_price_key, "reference_price_key"))
        if sb in (LeaseSettlementBasis.CASH, LeaseSettlementBasis.COMPOSITE):
            if self.reference_price is None and self.reference_price_key is None:
                raise ValueError(f"MetalLeasePayoff with settlement_basis={sb.value!r} requires reference_price or reference_price_key")
        resolve_accrual_fraction(
            start_date=self.start_date,
            end_date=self.end_date,
            day_count_convention=self.day_count_convention,
            explicit_accrual_fraction=self.accrual_fraction,
        )

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for name, key in (
            ("leased_quantity", self.leased_quantity_key),
            ("lease_rate", self.lease_rate_key),
            ("reference_price", self.reference_price_key),
        ):
            if key is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{name}",
                        dependency_kind="observable",
                        target_reference=key,
                    )
                )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        q, ok_q = resolve_linear_input(
            context,
            self.leased_quantity_key,
            static_value=None if self.leased_quantity_key is not None else self.leased_quantity,
            is_parameter=True,
        )
        r, ok_r = resolve_rate_decimal(context, self.lease_rate_key, static_value=self.lease_rate)
        missing = [
            *([] if (ok_q and q is not None) else [self.leased_quantity_key or "leased_quantity"]),
            *([] if (ok_r and r is not None) else [self.lease_rate_key or "lease_rate"]),
        ]

        px: Decimal | None = None
        if self.settlement_basis in (LeaseSettlementBasis.CASH, LeaseSettlementBasis.COMPOSITE):
            px, ok_p = resolve_linear_input(
                context,
                self.reference_price_key,
                static_value=None if self.reference_price_key is not None else self.reference_price,
                is_parameter=True,
            )
            if not ok_p or px is None:
                missing.append(self.reference_price_key or "reference_price")

        if missing or q is None or r is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.QUANTITY
                if self.settlement_basis is LeaseSettlementBasis.IN_KIND
                else PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        alpha = resolve_accrual_fraction(
            start_date=self.start_date,
            end_date=self.end_date,
            day_count_convention=self.day_count_convention,
            explicit_accrual_fraction=self.accrual_fraction,
        )
        in_kind_fee_qty = q * r * alpha

        if self.settlement_basis is LeaseSettlementBasis.IN_KIND:
            total_phys = (q + in_kind_fee_qty) if self.include_principal_return else in_kind_fee_qty
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.QUANTITY,
                mode=eval_mode,
                value=None,
                quantity=total_phys * self.contract_multiplier * self.position_side.sign,
                unit=self.commodity_unit,
                currency=self.currency,
                diagnostics=(
                    f"lease_fee_quantity={format(in_kind_fee_qty.normalize(), 'f')}",
                    f"accrual_fraction={format(alpha.normalize(), 'f')}",
                ),
            )

        assert px is not None
        cash_fee = in_kind_fee_qty * px
        signed_cash = apply_rounding(
            cash_fee * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        outcome = (
            PayoffOutcomeType.CASH
            if self.settlement_basis is LeaseSettlementBasis.CASH
            else PayoffOutcomeType.COMPOSITE
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=outcome,
            mode=eval_mode,
            value=signed_cash,
            quantity=q * self.contract_multiplier,
            unit=self.commodity_unit,
            currency=self.currency,
            diagnostics=(
                f"lease_fee_cash={format(cash_fee.normalize(), 'f')}",
                f"principal_return_quantity={format(q.normalize(), 'f')}",
                f"accrual_fraction={format(alpha.normalize(), 'f')}",
            ),
        )
