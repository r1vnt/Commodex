"""Agricultural crop yield protection payoff (Section 27)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseInsurancePayoff, ExternalClaimEligibility, resolve_external_claim_eligibility
from .deductible import DeductibleSpec, apply_deductible
from .payout_limit import apply_payout_limit

__all__ = ("CropYieldProtectionPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class CropYieldProtectionPayoff(BaseInsurancePayoff):
    """Crop yield protection: ``min(L_max, max(A * P_insured * max(c * Y_exp - Y_act, 0) - D, 0))``."""

    actual_yield_key: str
    expected_yield: Decimal  # APH / expected benchmark yield per area unit (e.g. bu/acre or t/ha)
    coverage_level: Decimal  # Fraction in (0, 1] (e.g. 0.75 = 75% yield guarantee)
    insured_area: Decimal  # Acres or hectares
    insured_price_per_unit: Decimal | None = None
    insured_price_key: str | None = None
    deductible: DeductibleSpec = DeductibleSpec()
    payout_limit: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "actual_yield_key", _text(self.actual_yield_key, "actual_yield_key"))
        ey = _exact_decimal(self.expected_yield, "expected_yield")
        cl = _exact_decimal(self.coverage_level, "coverage_level")
        area = _exact_decimal(self.insured_area, "insured_area")
        if ey <= _ZERO or area < _ZERO:
            raise ValueError("expected_yield must be > 0 and insured_area must be >= 0")
        if cl <= _ZERO or cl > Decimal("1"):
            raise ValueError("coverage_level must lie in (0, 1]")
        object.__setattr__(self, "expected_yield", ey)
        object.__setattr__(self, "coverage_level", cl)
        object.__setattr__(self, "insured_area", area)
        if self.insured_price_per_unit is not None:
            ip = _exact_decimal(self.insured_price_per_unit, "insured_price_per_unit")
            if ip < _ZERO:
                raise ValueError("insured_price_per_unit must be >= 0")
            object.__setattr__(self, "insured_price_per_unit", ip)
        if self.insured_price_key is not None:
            object.__setattr__(self, "insured_price_key", _text(self.insured_price_key, "insured_price_key"))
        if self.insured_price_per_unit is None and self.insured_price_key is None:
            raise ValueError("CropYieldProtectionPayoff requires insured_price_per_unit or insured_price_key")
        if not isinstance(self.deductible, DeductibleSpec):
            raise TypeError("deductible must be a DeductibleSpec")
        if self.payout_limit is not None:
            pl = _exact_decimal(self.payout_limit, "payout_limit")
            if pl < _ZERO:
                raise ValueError("payout_limit must be >= 0")
            object.__setattr__(self, "payout_limit", pl)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:actual_yield",
                dependency_kind="agricultural_observable",
                target_reference=self.actual_yield_key,
            )
        ]
        if self.insured_price_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:insured_price",
                    dependency_kind="observable",
                    target_reference=self.insured_price_key,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        elig, elig_miss = resolve_external_claim_eligibility(context, self.claim_eligibility_key)
        if elig is ExternalClaimEligibility.PENDING:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(elig_miss or "claim_eligibility",),
            )
        if elig is ExternalClaimEligibility.INELIGIBLE:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=_ZERO,
                currency=self.currency,
                unit=self.currency,
            )

        y_act, ok_y = resolve_linear_input(context, self.actual_yield_key)
        px, ok_p = resolve_linear_input(
            context,
            self.insured_price_key,
            static_value=None if self.insured_price_key is not None else self.insured_price_per_unit,
            is_parameter=True,
        )
        missing = [
            *([] if (ok_y and y_act is not None) else [self.actual_yield_key]),
            *([] if (ok_p and px is not None) else [self.insured_price_key or "insured_price"]),
        ]
        if missing or y_act is None or px is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        y_guar = self.expected_yield * self.coverage_level
        yield_shortfall = max(y_guar - y_act, _ZERO)
        gross_loss = self.insured_area * yield_shortfall * px
        net_loss, _ = apply_deductible(gross_loss, self.deductible)
        payout = apply_payout_limit(net_loss, self.payout_limit)
        signed = apply_rounding(
            payout * self.coinsurance_share * self.contract_multiplier * self.position_side.sign,
            self.rounding,
            unit=self.currency,
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=yield_shortfall * self.insured_area,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"guaranteed_yield={format(y_guar.normalize(), 'f')}",
                f"yield_shortfall_per_area={format(yield_shortfall.normalize(), 'f')}",
            ),
        )
