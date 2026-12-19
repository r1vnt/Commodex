"""Contractual collateral remuneration and margin transfer adjustment using Core Collateral conventions (Section 26).

Consumes Core Collateral conventions (NegativeRatePolicy, threshold, MTA, haircut) strictly for
contractual cashflows — never implementing CVA, FVA, or collateral optimisation.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ....core.conventions.collateral.enums import NegativeRatePolicy
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFinancingPayoff, resolve_accrual_fraction, resolve_rate_decimal

__all__ = (
    "CollateralAdjustmentMode",
    "CollateralAdjustmentPayoff",
)

_ZERO = Decimal("0")


class CollateralAdjustmentMode(StrEnum):
    """Contractual collateral adjustment type."""

    REMUNERATION = "remuneration"  # Cash collateral interest C_posted * r_eff * alpha
    MARGIN_CALL = "margin_call"  # Margin transfer subject to threshold, MTA, and haircut


@dataclass(frozen=True, kw_only=True)
class CollateralAdjustmentPayoff(BaseFinancingPayoff):
    """Contractual cash collateral remuneration or margin call calculation using Core Collateral rules."""

    adjustment_mode: CollateralAdjustmentMode = CollateralAdjustmentMode.REMUNERATION
    # Remuneration parameters
    posted_collateral_key: str | None = None
    remuneration_rate_key: str | None = None
    fixed_remuneration_rate: Decimal | None = None
    remuneration_spread: Decimal = _ZERO
    negative_rate_policy: NegativeRatePolicy = NegativeRatePolicy.PASS_THROUGH
    custom_rate_floor: Decimal | None = None
    start_date: date | None = None
    end_date: date | None = None
    accrual_fraction: Decimal | None = None
    # Margin-call parameters
    exposure_amount_key: str | None = None
    current_collateral_value_key: str | None = None
    exposure_threshold: Decimal = _ZERO
    minimum_transfer_amount: Decimal = _ZERO
    haircut_fraction: Decimal = _ZERO

    def __post_init__(self) -> None:
        super().__post_init__()
        am = (
            self.adjustment_mode
            if isinstance(self.adjustment_mode, CollateralAdjustmentMode)
            else CollateralAdjustmentMode(str(self.adjustment_mode))
        )
        object.__setattr__(self, "adjustment_mode", am)
        nrp = (
            self.negative_rate_policy
            if isinstance(self.negative_rate_policy, NegativeRatePolicy)
            else NegativeRatePolicy(str(self.negative_rate_policy))
        )
        object.__setattr__(self, "negative_rate_policy", nrp)
        object.__setattr__(self, "remuneration_spread", _exact_decimal(self.remuneration_spread, "remuneration_spread"))
        if self.custom_rate_floor is not None:
            object.__setattr__(self, "custom_rate_floor", _exact_decimal(self.custom_rate_floor, "custom_rate_floor"))
        if nrp is NegativeRatePolicy.CUSTOM_FLOOR and self.custom_rate_floor is None:
            raise ValueError("CUSTOM_FLOOR negative_rate_policy requires custom_rate_floor")
        for attr in ("exposure_threshold", "minimum_transfer_amount"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < _ZERO:
                raise ValueError(f"{attr} must be >= 0")
            object.__setattr__(self, attr, v)
        hc = _exact_decimal(self.haircut_fraction, "haircut_fraction")
        if hc < _ZERO or hc >= Decimal("1"):
            raise ValueError("haircut_fraction must lie in [0, 1)")
        object.__setattr__(self, "haircut_fraction", hc)

        if am is CollateralAdjustmentMode.REMUNERATION:
            if self.posted_collateral_key is None:
                raise ValueError("REMUNERATION mode requires posted_collateral_key")
            object.__setattr__(self, "posted_collateral_key", _text(self.posted_collateral_key, "posted_collateral_key"))
            if self.remuneration_rate_key is not None:
                object.__setattr__(self, "remuneration_rate_key", _text(self.remuneration_rate_key, "remuneration_rate_key"))
            if self.fixed_remuneration_rate is not None:
                object.__setattr__(
                    self, "fixed_remuneration_rate", _exact_decimal(self.fixed_remuneration_rate, "fixed_remuneration_rate")
                )
            if self.remuneration_rate_key is None and self.fixed_remuneration_rate is None:
                raise ValueError("REMUNERATION mode requires remuneration_rate_key or fixed_remuneration_rate")
            resolve_accrual_fraction(
                start_date=self.start_date,
                end_date=self.end_date,
                day_count_convention=self.day_count_convention,
                explicit_accrual_fraction=self.accrual_fraction,
            )
        else:
            if self.exposure_amount_key is None or self.current_collateral_value_key is None:
                raise ValueError("MARGIN_CALL mode requires exposure_amount_key and current_collateral_value_key")
            object.__setattr__(self, "exposure_amount_key", _text(self.exposure_amount_key, "exposure_amount_key"))
            object.__setattr__(
                self, "current_collateral_value_key", _text(self.current_collateral_value_key, "current_collateral_value_key")
            )

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for name, key in (
            ("posted_collateral", self.posted_collateral_key),
            ("remuneration_rate", self.remuneration_rate_key),
            ("exposure_amount", self.exposure_amount_key),
            ("current_collateral", self.current_collateral_value_key),
        ):
            if key is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{name}",
                        dependency_kind="collateral_input",
                        target_reference=key,
                    )
                )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        if self.adjustment_mode is CollateralAdjustmentMode.REMUNERATION:
            assert self.posted_collateral_key is not None
            posted, ok_c = resolve_linear_input(context, self.posted_collateral_key)
            rate, ok_r = resolve_rate_decimal(context, self.remuneration_rate_key, static_value=self.fixed_remuneration_rate)
            missing = [
                *([] if (ok_c and posted is not None) else [self.posted_collateral_key]),
                *([] if (ok_r and rate is not None) else [self.remuneration_rate_key or "remuneration_rate"]),
            ]
            if missing or posted is None or rate is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.UNRESOLVED,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=tuple(missing),
                )
            eff_rate = rate + self.remuneration_spread
            if self.negative_rate_policy is NegativeRatePolicy.FLOOR_AT_ZERO and eff_rate < _ZERO:
                eff_rate = _ZERO
            elif (
                self.negative_rate_policy is NegativeRatePolicy.CUSTOM_FLOOR
                and self.custom_rate_floor is not None
                and eff_rate < self.custom_rate_floor
            ):
                eff_rate = self.custom_rate_floor
            alpha = resolve_accrual_fraction(
                start_date=self.start_date,
                end_date=self.end_date,
                day_count_convention=self.day_count_convention,
                explicit_accrual_fraction=self.accrual_fraction,
            )
            amt = posted * eff_rate * alpha
            signed = apply_rounding(
                amt * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
            )
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=signed,
                quantity=posted * self.contract_multiplier,
                currency=self.currency,
                unit=self.currency,
                diagnostics=(
                    f"effective_remuneration_rate={format(eff_rate.normalize(), 'f')}",
                    f"negative_rate_policy={self.negative_rate_policy.value}",
                ),
            )

        assert self.exposure_amount_key is not None and self.current_collateral_value_key is not None
        exp, ok_e = resolve_linear_input(context, self.exposure_amount_key)
        col, ok_c = resolve_linear_input(context, self.current_collateral_value_key)
        missing = [
            *([] if (ok_e and exp is not None) else [self.exposure_amount_key]),
            *([] if (ok_c and col is not None) else [self.current_collateral_value_key]),
        ]
        if missing or exp is None or col is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        effective_col = col * (Decimal("1") - self.haircut_fraction)
        required_col = max(exp - self.exposure_threshold, _ZERO)
        raw_transfer = required_col - effective_col
        transfer = raw_transfer if abs(raw_transfer) >= self.minimum_transfer_amount else _ZERO
        signed = apply_rounding(
            transfer * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=effective_col * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"required_collateral={format(required_col.normalize(), 'f')}",
                f"effective_collateral={format(effective_col.normalize(), 'f')}",
                f"mta_applied={abs(raw_transfer) < self.minimum_transfer_amount}",
            ),
        )
