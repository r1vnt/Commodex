"""Layered insurance / excess-of-loss coverage tower payoff (Section 27)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseInsurancePayoff, ExternalClaimEligibility, resolve_external_claim_eligibility

__all__ = (
    "CoverageLayerSpec",
    "LayeredCoverageEvaluation",
    "evaluate_coverage_layers",
    "LayeredCoveragePayoff",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class CoverageLayerSpec:
    """Single coverage layer ``participation_share * min(layer_limit, max(L - attachment_point, 0))``."""

    layer_id: str
    attachment_point: Decimal
    layer_limit: Decimal
    participation_share: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        object.__setattr__(self, "layer_id", _text(self.layer_id, "layer_id"))
        ap = _exact_decimal(self.attachment_point, "attachment_point")
        ll = _exact_decimal(self.layer_limit, "layer_limit")
        ps = _exact_decimal(self.participation_share, "participation_share")
        if ap < _ZERO or ll < _ZERO:
            raise ValueError("attachment_point and layer_limit must be >= 0")
        if ps <= _ZERO or ps > Decimal("1"):
            raise ValueError("participation_share must lie in (0, 1]")
        object.__setattr__(self, "attachment_point", ap)
        object.__setattr__(self, "layer_limit", ll)
        object.__setattr__(self, "participation_share", ps)

    @property
    def exhaustion_point(self) -> Decimal:
        return self.attachment_point + self.layer_limit


@dataclass(frozen=True, slots=True, kw_only=True)
class LayeredCoverageEvaluation:
    """Itemized payouts across all layers in a coverage tower."""

    gross_loss: Decimal
    layer_payouts: tuple[tuple[str, Decimal], ...]
    total_payout: Decimal


def evaluate_coverage_layers(loss: Decimal, layers: Sequence[CoverageLayerSpec]) -> LayeredCoverageEvaluation:
    """Evaluate a recognised loss across a stack of coverage layers."""
    lv = max(_exact_decimal(loss, "loss"), _ZERO)
    breakdown: list[tuple[str, Decimal]] = []
    total = _ZERO
    for layer in layers:
        payout = layer.participation_share * min(layer.layer_limit, max(lv - layer.attachment_point, _ZERO))
        breakdown.append((layer.layer_id, payout))
        total += payout
    return LayeredCoverageEvaluation(gross_loss=lv, layer_payouts=tuple(breakdown), total_payout=total)


@dataclass(frozen=True, kw_only=True)
class LayeredCoveragePayoff(BaseInsurancePayoff):
    """Layered excess-of-loss tower payoff evaluating an external loss or underlying payoff across multiple layers."""

    layers: tuple[CoverageLayerSpec, ...]
    loss_key: str | None = None
    underlying_payoff: BaseInsurancePayoff | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        ls = tuple(self.layers)
        if not ls:
            raise ValueError("LayeredCoveragePayoff requires at least one CoverageLayerSpec")
        for layer in ls:
            if not isinstance(layer, CoverageLayerSpec):
                raise TypeError("layers must contain CoverageLayerSpec instances")
        object.__setattr__(self, "layers", ls)
        if self.loss_key is not None:
            object.__setattr__(self, "loss_key", _text(self.loss_key, "loss_key"))
        if self.underlying_payoff is not None and not isinstance(self.underlying_payoff, BaseInsurancePayoff):
            raise TypeError("underlying_payoff must be a BaseInsurancePayoff")
        if self.loss_key is None and self.underlying_payoff is None:
            raise ValueError("LayeredCoveragePayoff requires loss_key or underlying_payoff")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        if self.underlying_payoff is not None:
            return self.underlying_payoff.get_dependencies()
        assert self.loss_key is not None
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:loss",
                dependency_kind="insurance_input",
                target_reference=self.loss_key,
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
                diagnostics=("claim_eligibility=ineligible",),
            )

        if self.underlying_payoff is not None:
            inner = self.underlying_payoff.evaluate(context)
            if inner.status is not EvaluationStatus.COMPLETE or inner.value is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=inner.status,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=inner.unresolved_requirements,
                    component_results=(inner,),
                )
            loss_val = inner.value
        else:
            lv, ok = resolve_linear_input(context, self.loss_key)
            if not ok or lv is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.UNRESOLVED,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=(self.loss_key or "loss",),
                )
            loss_val = lv

        ev = evaluate_coverage_layers(loss_val, self.layers)
        comp = tuple(
            PayoffResult(
                payoff_id=f"{self.payoff_id}:{lid}",
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=amt,
                currency=self.currency,
                unit=self.currency,
            )
            for lid, amt in ev.layer_payouts
        )
        signed = apply_rounding(
            ev.total_payout * self.coinsurance_share * self.contract_multiplier * self.position_side.sign,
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
            component_results=comp,
            diagnostics=(
                f"gross_loss={format(ev.gross_loss.normalize(), 'f')}",
                f"layers={len(self.layers)}",
            ),
        )
