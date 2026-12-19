"""Agricultural crop revenue protection payoff (with optional Harvest Price Option) (Section 27)."""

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

__all__ = ("CropRevenueProtectionPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class CropRevenueProtectionPayoff(BaseInsurancePayoff):
    """Crop revenue protection: ``min(L_max, max(R_guarantee - R_actual - D, 0))``.

    When ``include_harvest_price_option=True`` (standard RP), ``P_guarantee = max(P_projected, P_harvest)``.
    When ``False`` (RP-HPE), ``P_guarantee = P_projected``.
    """

    actual_yield_key: str
    harvest_price_key: str
    expected_yield: Decimal
    projected_price: Decimal
    coverage_level: Decimal
    insured_area: Decimal
    include_harvest_price_option: bool = True
    deductible: DeductibleSpec = DeductibleSpec()
    payout_limit: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "actual_yield_key", _text(self.actual_yield_key, "actual_yield_key"))
        object.__setattr__(self, "harvest_price_key", _text(self.harvest_price_key, "harvest_price_key"))
        ey = _exact_decimal(self.expected_yield, "expected_yield")
        pp = _exact_decimal(self.projected_price, "projected_price")
        cl = _exact_decimal(self.coverage_level, "coverage_level")
        area = _exact_decimal(self.insured_area, "insured_area")
        if ey <= _ZERO or pp < _ZERO or area < _ZERO:
            raise ValueError("expected_yield must be > 0; projected_price and insured_area must be >= 0")
        if cl <= _ZERO or cl > Decimal("1"):
            raise ValueError("coverage_level must lie in (0, 1]")
        object.__setattr__(self, "expected_yield", ey)
        object.__setattr__(self, "projected_price", pp)
        object.__setattr__(self, "coverage_level", cl)
        object.__setattr__(self, "insured_area", area)
        if not isinstance(self.deductible, DeductibleSpec):
            raise TypeError("deductible must be a DeductibleSpec")
        if self.payout_limit is not None:
            pl = _exact_decimal(self.payout_limit, "payout_limit")
            if pl < _ZERO:
                raise ValueError("payout_limit must be >= 0")
            object.__setattr__(self, "payout_limit", pl)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:actual_yield",
                dependency_kind="agricultural_observable",
                target_reference=self.actual_yield_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:harvest_price",
                dependency_kind="observable",
                target_reference=self.harvest_price_key,
            ),
        )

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
        p_harv, ok_p = resolve_linear_input(context, self.harvest_price_key)
        missing = [
            *([] if (ok_y and y_act is not None) else [self.actual_yield_key]),
            *([] if (ok_p and p_harv is not None) else [self.harvest_price_key]),
        ]
        if missing or y_act is None or p_harv is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        p_guar = max(self.projected_price, p_harv) if self.include_harvest_price_option else self.projected_price
        rev_guar = self.insured_area * self.coverage_level * self.expected_yield * p_guar
        rev_act = self.insured_area * y_act * p_harv
        gross_loss = max(rev_guar - rev_act, _ZERO)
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
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"revenue_guarantee={format(rev_guar.normalize(), 'f')}",
                f"actual_revenue={format(rev_act.normalize(), 'f')}",
            ),
        )
