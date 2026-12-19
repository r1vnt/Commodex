"""Multi-asset rainbow digital payoff with strict 3-valued unconfirmed semantics (Section 14.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ..base import PayoffCapability
from ..digital.threshold import ThresholdCondition, ThresholdDirection, TriggerStatus, evaluate_threshold_value
from ..enums import BoundaryTreatment, EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffResult
from .base import BaseRainbowPayoff, RainbowComparisonBasis

__all__ = (
    "RainbowDigitalMode",
    "RainbowMultiAssetDigitalPayoff",
)


class RainbowDigitalMode(StrEnum):
    """Multi-asset threshold aggregation rule for rainbow digitals."""

    ALL = "all"
    ANY = "any"
    AT_LEAST_M = "at_least_m"


@dataclass(frozen=True, kw_only=True)
class RainbowMultiAssetDigitalPayoff(BaseRainbowPayoff):
    """Digital payout ``C`` conditional on comparable ``X_i`` crossing thresholds (strict 3-valued logic)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.CONDITIONAL,
            PayoffCapability.MULTI_ASSET,
            PayoffCapability.SCALAR,
        }
    )

    payout_amount: Decimal
    threshold: Decimal
    direction: ThresholdDirection = ThresholdDirection.ABOVE
    boundary: BoundaryTreatment = BoundaryTreatment.INCLUSIVE
    digital_mode: RainbowDigitalMode = RainbowDigitalMode.ALL
    min_required: int | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        pa = _exact_decimal(self.payout_amount, "payout_amount")
        if pa < Decimal("0"):
            raise ValueError("payout_amount must be >= 0")
        object.__setattr__(self, "payout_amount", pa)
        object.__setattr__(self, "threshold", _exact_decimal(self.threshold, "threshold"))
        d = self.direction if isinstance(self.direction, ThresholdDirection) else ThresholdDirection(str(self.direction))
        if d not in (ThresholdDirection.ABOVE, ThresholdDirection.BELOW):
            raise ValueError("RainbowMultiAssetDigitalPayoff supports ABOVE or BELOW direction")
        object.__setattr__(self, "direction", d)
        b = self.boundary if isinstance(self.boundary, BoundaryTreatment) else BoundaryTreatment(str(self.boundary))
        object.__setattr__(self, "boundary", b)
        dm = self.digital_mode if isinstance(self.digital_mode, RainbowDigitalMode) else RainbowDigitalMode(str(self.digital_mode))
        object.__setattr__(self, "digital_mode", dm)
        if dm is RainbowDigitalMode.AT_LEAST_M:
            if self.min_required is None or isinstance(self.min_required, bool) or not isinstance(self.min_required, int):
                raise ValueError("AT_LEAST_M requires integer min_required")
            if self.min_required < 1 or self.min_required > len(self.assets):
                raise ValueError(f"min_required must be in [1, {len(self.assets)}]")

    def _effective_required_count(self) -> int:
        if self.digital_mode is RainbowDigitalMode.ALL:
            return len(self.assets)
        if self.digital_mode is RainbowDigitalMode.ANY:
            return 1
        assert self.min_required is not None
        return self.min_required

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        comp = self.resolve_comparable_values(context)
        q_val, ok_q = resolve_linear_input(context, self.quantity_reference, static_value=self.quantity)
        q_miss = () if (ok_q and q_val is not None) else (self.quantity_reference or "quantity",)

        cond_template = ThresholdCondition(
            observable_key="comparable",
            level=self.threshold,
            direction=self.direction,
            boundary=self.boundary,
        )
        triggered = 0
        not_triggered = 0
        for _, x_val in comp.values:
            if evaluate_threshold_value(x_val, cond_template):
                triggered += 1
            else:
                not_triggered += 1

        total_assets = len(self.assets)
        unconfirmed = total_assets - triggered - not_triggered
        required = self._effective_required_count()

        if triggered >= required:
            trig_status = TriggerStatus.TRIGGERED
        elif triggered + unconfirmed < required:
            trig_status = TriggerStatus.NOT_TRIGGERED
        else:
            trig_status = TriggerStatus.UNCONFIRMED

        if trig_status is TriggerStatus.UNCONFIRMED or q_miss:
            unres = tuple(dict.fromkeys((*comp.unresolved, *q_miss)))
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if (triggered + not_triggered) > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=unres,
                diagnostics=(
                    f"trigger_status={trig_status.value}",
                    f"triggered={triggered}",
                    f"unconfirmed={unconfirmed}",
                    f"required={required}",
                ),
            )

        assert q_val is not None
        total_qty = q_val * self.contract_multiplier
        raw_amount = self.payout_amount if trig_status is TriggerStatus.TRIGGERED else Decimal("0")
        signed = apply_rounding(
            raw_amount * total_qty * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=total_qty,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"trigger_status={trig_status.value}",
                f"triggered={triggered}",
                f"not_triggered={not_triggered}",
                f"required={required}",
            ),
        )
