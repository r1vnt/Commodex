"""Commodity basis linear payoff ``Pi = Q * (S_local - S_benchmark - K_basis)`` (Section 7.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..enums import EvaluationStatus
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseLinearPayoff,
    QuotationScale,
    _extract_mode,
    apply_cap_floor,
    apply_quotation_scale,
    build_linear_result,
    resolve_linear_input,
    validate_contract_multiplier,
)

__all__ = ("BasisSwapPayoff",)


@dataclass(frozen=True, kw_only=True)
class BasisSwapPayoff(BaseLinearPayoff):
    """Location or grade basis payoff ``Pi = sign * Q * multiplier * (S_local - S_benchmark - agreed_basis)``."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.LINEAR, PayoffCapability.MULTI_ASSET, PayoffCapability.TERMINAL}
    )

    local_reference_key: str
    benchmark_reference_key: str
    agreed_basis: Decimal = Decimal("0")
    quantity: Decimal | None = None
    quantity_reference: str | None = None
    contract_multiplier: Decimal = Decimal("1")
    local_scale: QuotationScale | None = None
    benchmark_scale: QuotationScale | None = None
    price_unit: str | None = None
    quantity_unit: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "local_reference_key", _text(self.local_reference_key, "local_reference_key"))
        object.__setattr__(self, "benchmark_reference_key", _text(self.benchmark_reference_key, "benchmark_reference_key"))
        object.__setattr__(self, "agreed_basis", _exact_decimal(self.agreed_basis, "agreed_basis"))
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError(f"quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("BasisSwapPayoff requires either quantity or quantity_reference")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:local",
                dependency_kind="observable",
                target_reference=self.local_reference_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:benchmark",
                dependency_kind="observable",
                target_reference=self.benchmark_reference_key,
            ),
        ]
        if self.quantity_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:quantity",
                    dependency_kind="observable",
                    target_reference=self.quantity_reference,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        missing: list[str] = []

        loc, ok_l = resolve_linear_input(context, self.local_reference_key, expected_unit=self.price_unit)
        if not ok_l or loc is None:
            missing.append(self.local_reference_key)
        bench, ok_b = resolve_linear_input(context, self.benchmark_reference_key, expected_unit=self.price_unit)
        if not ok_b or bench is None:
            missing.append(self.benchmark_reference_key)
        qty, ok_q = resolve_linear_input(
            context, self.quantity_reference, static_value=self.quantity, expected_unit=self.quantity_unit
        )
        if not ok_q or qty is None:
            missing.append(self.quantity_reference or "quantity")

        if missing:
            return build_linear_result(
                payoff_id=self.payoff_id,
                mode=mode,
                signed_value=None,
                currency=self.output_currency,
                status=EvaluationStatus.UNRESOLVED,
                unresolved=tuple(missing),
            )

        assert loc is not None and bench is not None and qty is not None
        self._validate_price_sign(loc, "local price")
        self._validate_price_sign(bench, "benchmark price")

        loc_s = apply_quotation_scale(loc, self.local_scale or self.quotation_scale)
        bench_s = apply_quotation_scale(bench, self.benchmark_scale or self.quotation_scale)
        basis_diff = apply_cap_floor(loc_s - bench_s - self.agreed_basis, self.cap_floor, target="price")

        total_qty = qty * self.contract_multiplier
        raw = total_qty * basis_diff
        final, fx_missing = self._finalize_amount(raw, context)
        if fx_missing:
            return build_linear_result(
                payoff_id=self.payoff_id,
                mode=mode,
                signed_value=None,
                currency=self.output_currency,
                quantity=total_qty,
                status=EvaluationStatus.UNRESOLVED,
                unresolved=fx_missing,
            )
        return build_linear_result(
            payoff_id=self.payoff_id,
            mode=mode,
            signed_value=final,
            currency=self.output_currency,
            quantity=total_qty,
        )
