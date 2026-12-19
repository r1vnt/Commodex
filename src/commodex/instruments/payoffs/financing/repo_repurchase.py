"""Commodity repo repurchase payoff ``P_repurchase = P_purchase * (1 + r_repo * alpha)`` (Section 26.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.dimensional import validate_unit_string
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFinancingPayoff, resolve_accrual_fraction, resolve_rate_decimal

__all__ = ("RepoRepurchasePayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class RepoRepurchasePayoff(BaseFinancingPayoff):
    """Commodity repo repurchase obligation combining cash repurchase payment and commodity return."""

    commodity_quantity: Decimal
    commodity_unit: str = "t"
    purchase_price_amount: Decimal | None = None  # Total spot funding advanced (or derived from spot_price * Q * (1-haircut))
    spot_price_per_unit: Decimal | None = None
    haircut_fraction: Decimal = _ZERO
    repo_rate: Decimal | None = None
    repo_rate_key: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    accrual_fraction: Decimal | None = None
    storage_and_insurance_fee: Decimal = _ZERO

    def __post_init__(self) -> None:
        super().__post_init__()
        cq = _exact_decimal(self.commodity_quantity, "commodity_quantity")
        if cq <= _ZERO:
            raise ValueError("commodity_quantity must be > 0")
        object.__setattr__(self, "commodity_quantity", cq)
        cu = _text(self.commodity_unit, "commodity_unit")
        validate_unit_string(cu)
        object.__setattr__(self, "commodity_unit", cu)
        if self.purchase_price_amount is not None:
            pp = _exact_decimal(self.purchase_price_amount, "purchase_price_amount")
            if pp <= _ZERO:
                raise ValueError("purchase_price_amount must be > 0")
            object.__setattr__(self, "purchase_price_amount", pp)
        if self.spot_price_per_unit is not None:
            sp = _exact_decimal(self.spot_price_per_unit, "spot_price_per_unit")
            if sp <= _ZERO:
                raise ValueError("spot_price_per_unit must be > 0")
            object.__setattr__(self, "spot_price_per_unit", sp)
        if self.purchase_price_amount is None and self.spot_price_per_unit is None:
            raise ValueError("RepoRepurchasePayoff requires purchase_price_amount or spot_price_per_unit")
        hc = _exact_decimal(self.haircut_fraction, "haircut_fraction")
        if hc < _ZERO or hc >= Decimal("1"):
            raise ValueError("haircut_fraction must lie in [0, 1)")
        object.__setattr__(self, "haircut_fraction", hc)
        if self.repo_rate is not None:
            object.__setattr__(self, "repo_rate", _exact_decimal(self.repo_rate, "repo_rate"))
        if self.repo_rate_key is not None:
            object.__setattr__(self, "repo_rate_key", _text(self.repo_rate_key, "repo_rate_key"))
        if self.repo_rate is None and self.repo_rate_key is None:
            raise ValueError("RepoRepurchasePayoff requires repo_rate or repo_rate_key")
        sf = _exact_decimal(self.storage_and_insurance_fee, "storage_and_insurance_fee")
        if sf < _ZERO:
            raise ValueError("storage_and_insurance_fee must be >= 0")
        object.__setattr__(self, "storage_and_insurance_fee", sf)
        resolve_accrual_fraction(
            start_date=self.start_date,
            end_date=self.end_date,
            day_count_convention=self.day_count_convention,
            explicit_accrual_fraction=self.accrual_fraction,
        )

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        if self.repo_rate_key is None:
            return ()
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:repo_rate",
                dependency_kind="rate_observable",
                target_reference=self.repo_rate_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        r_repo, ok_r = resolve_rate_decimal(context, self.repo_rate_key, static_value=self.repo_rate)
        if not ok_r or r_repo is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.repo_rate_key or "repo_rate",),
            )

        if self.purchase_price_amount is not None:
            funded = self.purchase_price_amount
        else:
            assert self.spot_price_per_unit is not None
            funded = self.commodity_quantity * self.spot_price_per_unit * (Decimal("1") - self.haircut_fraction)

        alpha = resolve_accrual_fraction(
            start_date=self.start_date,
            end_date=self.end_date,
            day_count_convention=self.day_count_convention,
            explicit_accrual_fraction=self.accrual_fraction,
        )
        repo_interest = funded * r_repo * alpha
        repurchase_price = funded + repo_interest + self.storage_and_insurance_fee
        signed = apply_rounding(
            repurchase_price * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.COMPOSITE,
            mode=eval_mode,
            value=signed,
            quantity=self.commodity_quantity * self.contract_multiplier,
            unit=self.commodity_unit,
            currency=self.currency,
            diagnostics=(
                f"funded_purchase_price={format(funded.normalize(), 'f')}",
                f"repo_interest={format(repo_interest.normalize(), 'f')}",
                f"repurchase_price={format(repurchase_price.normalize(), 'f')}",
            ),
        )
