"""Production shortfall insurance / parametric volume coverage payoff (Section 27)."""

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

__all__ = ("InsuranceProductionShortfallPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class InsuranceProductionShortfallPayoff(BaseInsurancePayoff):
    """Covers physical output shortfall below ``coverage_level * expected_production`` subject to deductible and limit."""

    actual_production_key: str
    expected_production: Decimal
    coverage_level: Decimal = Decimal("1")
    insured_unit_value: Decimal | None = None
    insured_unit_value_key: str | None = None
    deductible: DeductibleSpec = DeductibleSpec()
    payout_limit: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "actual_production_key", _text(self.actual_production_key, "actual_production_key"))
        ep = _exact_decimal(self.expected_production, "expected_production")
        cl = _exact_decimal(self.coverage_level, "coverage_level")
        if ep <= _ZERO:
            raise ValueError("expected_production must be > 0")
        if cl <= _ZERO or cl > Decimal("1"):
            raise ValueError("coverage_level must lie in (0, 1]")
        object.__setattr__(self, "expected_production", ep)
        object.__setattr__(self, "coverage_level", cl)
        if self.insured_unit_value is not None:
            uv = _exact_decimal(self.insured_unit_value, "insured_unit_value")
            if uv < _ZERO:
                raise ValueError("insured_unit_value must be >= 0")
            object.__setattr__(self, "insured_unit_value", uv)
        if self.insured_unit_value_key is not None:
            object.__setattr__(self, "insured_unit_value_key", _text(self.insured_unit_value_key, "insured_unit_value_key"))
        if self.insured_unit_value is None and self.insured_unit_value_key is None:
            raise ValueError("InsuranceProductionShortfallPayoff requires insured_unit_value or insured_unit_value_key")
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
                dependency_id=f"{self.payoff_id}:actual_production",
                dependency_kind="production_observable",
                target_reference=self.actual_production_key,
            )
        ]
        if self.insured_unit_value_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:unit_value",
                    dependency_kind="observable",
                    target_reference=self.insured_unit_value_key,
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

        q_act, ok_q = resolve_linear_input(context, self.actual_production_key)
        uv, ok_u = resolve_linear_input(
            context,
            self.insured_unit_value_key,
            static_value=None if self.insured_unit_value_key is not None else self.insured_unit_value,
            is_parameter=True,
        )
        missing = [
            *([] if (ok_q and q_act is not None) else [self.actual_production_key]),
            *([] if (ok_u and uv is not None) else [self.insured_unit_value_key or "insured_unit_value"]),
        ]
        if missing or q_act is None or uv is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        baseline = self.expected_production * self.coverage_level
        shortfall = max(baseline - q_act, _ZERO)
        gross_loss = shortfall * uv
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
            quantity=shortfall * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"production_shortfall={format(shortfall.normalize(), 'f')}",),
        )
