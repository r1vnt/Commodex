"""Futures variation settlement payoff ``VM_t = n * Q * (F_t - F_{t-1})`` (Section 7.4)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..enums import EvaluationMode, EvaluationStatus
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseLinearPayoff,
    LinearDirection,
    RoundingConfig,
    _extract_mode,
    apply_quotation_scale,
    apply_rounding,
    build_linear_result,
    resolve_linear_input,
    validate_contract_multiplier,
)

__all__ = (
    "VariationSettlementPayoff",
    "evaluate_variation_settlement",
    "evaluate_variation_series",
)


@dataclass(frozen=True, kw_only=True)
class VariationSettlementPayoff(BaseLinearPayoff):
    """Single-step variation margin payoff ``VM_t = sign * n * Q * (F_t - F_{t-1})`` (Section 7.4)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.LINEAR, PayoffCapability.SCALAR, PayoffCapability.STATE_DEPENDENT}
    )

    current_settlement_key: str
    previous_settlement_key: str
    contract_count: Decimal
    contract_multiplier: Decimal
    price_unit: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "current_settlement_key", _text(self.current_settlement_key, "current_settlement_key"))
        object.__setattr__(self, "previous_settlement_key", _text(self.previous_settlement_key, "previous_settlement_key"))
        if self.current_settlement_key == self.previous_settlement_key:
            raise ValueError("current_settlement_key and previous_settlement_key must be distinct")
        cnt = _exact_decimal(self.contract_count, "contract_count")
        if cnt < Decimal("0"):
            raise ValueError(f"contract_count must be >= 0 (got {cnt})")
        object.__setattr__(self, "contract_count", cnt)
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:f_t",
                dependency_kind="observable",
                target_reference=self.current_settlement_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:f_t_minus_1",
                dependency_kind="observable",
                target_reference=self.previous_settlement_key,
            ),
        ]
        if self.fx_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:fx",
                    dependency_kind="fx",
                    target_reference=self.fx_reference,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        missing: list[str] = []

        f_t, ok_t = resolve_linear_input(context, self.current_settlement_key, expected_unit=self.price_unit)
        if not ok_t or f_t is None:
            missing.append(self.current_settlement_key)

        f_prev, ok_p = resolve_linear_input(context, self.previous_settlement_key, expected_unit=self.price_unit)
        if not ok_p or f_prev is None:
            missing.append(self.previous_settlement_key)

        if missing:
            return build_linear_result(
                payoff_id=self.payoff_id,
                mode=mode,
                signed_value=None,
                currency=self.output_currency,
                status=EvaluationStatus.UNRESOLVED,
                unresolved=tuple(missing),
            )

        assert f_t is not None and f_prev is not None
        self._validate_price_sign(f_t, "F_t")
        self._validate_price_sign(f_prev, "F_{t-1}")

        f_t_s = apply_quotation_scale(f_t, self.quotation_scale)
        f_prev_s = apply_quotation_scale(f_prev, self.quotation_scale)
        total_qty = self.contract_count * self.contract_multiplier
        raw = total_qty * (f_t_s - f_prev_s)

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


def evaluate_variation_settlement(
    *,
    f_t: Decimal | int | str,
    f_prev: Decimal | int | str,
    contract_count: Decimal | int | str,
    contract_multiplier: Decimal | int | str,
    currency: str,
    direction: LinearDirection = LinearDirection.LONG,
    rounding: RoundingConfig | None = None,
    payoff_id: str = "variation_settlement",
) -> PayoffResult:
    """Direct helper computing ``VM_t = sign * n * Q * (F_t - F_{t-1})``."""
    payoff = VariationSettlementPayoff(
        payoff_id=payoff_id,
        current_settlement_key="F_t",
        previous_settlement_key="F_prev",
        contract_count=_exact_decimal(contract_count, "contract_count"),
        contract_multiplier=validate_contract_multiplier(contract_multiplier),
        currency=currency,
        direction=direction,
        rounding=rounding,
    )
    return payoff.evaluate(
        {"F_t": _exact_decimal(f_t, "f_t"), "F_prev": _exact_decimal(f_prev, "f_prev")}
    )


def evaluate_variation_series(
    *,
    entry_price: Decimal | int | str,
    settlement_prices: Sequence[Decimal | int | str],
    contract_count: Decimal | int | str,
    contract_multiplier: Decimal | int | str,
    currency: str,
    direction: LinearDirection = LinearDirection.LONG,
    rounding: RoundingConfig | None = None,
    payoff_id: str = "variation_series",
) -> PayoffResult:
    """Evaluate a chronological sequence of daily/final variation margins without double-discharging entry-to-expiry."""
    if not settlement_prices:
        raise ValueError("settlement_prices must be non-empty")
    prev = _exact_decimal(entry_price, "entry_price")
    cnt = _exact_decimal(contract_count, "contract_count")
    mult = validate_contract_multiplier(contract_multiplier)
    total_qty = cnt * mult

    step_results: list[PayoffResult] = []
    cumulative = Decimal("0")
    for idx, raw_p in enumerate(settlement_prices, start=1):
        curr = _exact_decimal(raw_p, f"settlement_prices[{idx - 1}]")
        step_val = direction.sign * total_qty * (curr - prev)
        step_val = apply_rounding(step_val, rounding, unit=currency)
        step_results.append(
            build_linear_result(
                payoff_id=f"{payoff_id}:step_{idx}",
                mode=EvaluationMode.REALISED,
                signed_value=step_val,
                currency=currency,
                quantity=total_qty,
            )
        )
        cumulative += step_val
        prev = curr

    return build_linear_result(
        payoff_id=payoff_id,
        mode=EvaluationMode.REALISED,
        signed_value=cumulative,
        currency=currency,
        quantity=total_qty,
        component_results=tuple(step_results),
        diagnostics=(f"steps={len(step_results)}", "no_double_discharge=true"),
    )
