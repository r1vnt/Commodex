"""Parametric rainfall protection (deficit or excess rain) via observables/weather/rainfall (Section 27)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...observables.weather.rainfall import accumulate_rainfall
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from ..weather.base import (
    WeatherObservationResolutionConfig,
    apply_station_rules,
    extract_index_or_observations,
    resolve_weather_payload,
)
from .base import BaseInsurancePayoff, ExternalClaimEligibility, resolve_external_claim_eligibility
from .parametric import (
    ParametricPayoutMode,
    ParametricStepTier,
    ParametricTriggerDirection,
    evaluate_parametric_index,
)
from .payout_limit import apply_payout_limit

__all__ = ("RainfallProtectionPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class RainfallProtectionPayoff(BaseInsurancePayoff):
    """Parametric rainfall coverage (binary, graduated-linear, or stepped) using ``accumulate_rainfall``."""

    observations_key: str
    payout_amount: Decimal
    target_unit: str = "mm"
    payout_mode: ParametricPayoutMode = ParametricPayoutMode.GRADUATED_LINEAR
    trigger_direction: ParametricTriggerDirection = ParametricTriggerDirection.BELOW
    trigger_level: Decimal | None = None
    exhaustion_level: Decimal | None = None
    step_tiers: tuple[ParametricStepTier, ...] = ()
    payout_limit: Decimal | None = None
    resolution_config: WeatherObservationResolutionConfig = WeatherObservationResolutionConfig()

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "observations_key", _text(self.observations_key, "observations_key"))
        pa = _exact_decimal(self.payout_amount, "payout_amount")
        if pa < _ZERO:
            raise ValueError("payout_amount must be >= 0")
        object.__setattr__(self, "payout_amount", pa)
        object.__setattr__(self, "target_unit", _text(self.target_unit, "target_unit"))
        pm = (
            self.payout_mode
            if isinstance(self.payout_mode, ParametricPayoutMode)
            else ParametricPayoutMode(str(self.payout_mode))
        )
        td = (
            self.trigger_direction
            if isinstance(self.trigger_direction, ParametricTriggerDirection)
            else ParametricTriggerDirection(str(self.trigger_direction))
        )
        object.__setattr__(self, "payout_mode", pm)
        object.__setattr__(self, "trigger_direction", td)
        for attr in ("trigger_level", "exhaustion_level", "payout_limit"):
            v = getattr(self, attr)
            if v is not None:
                object.__setattr__(self, attr, _exact_decimal(v, attr))
        object.__setattr__(self, "step_tiers", tuple(self.step_tiers))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:rainfall",
                dependency_kind="weather_observable",
                target_reference=self.observations_key,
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

        raw, ok = resolve_weather_payload(context, self.observations_key)
        if not ok or raw is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.observations_key,),
            )

        scalar, obs_seq, _ = extract_index_or_observations(raw)
        if scalar is not None:
            total_rain = scalar
        elif obs_seq is not None:
            filtered = apply_station_rules(obs_seq, self.resolution_config)
            total_rain = accumulate_rainfall(
                filtered,
                target_unit=self.target_unit,
                allow_forecasts=self.resolution_config.allow_forecasts,
            )
        else:
            raise TypeError("RainfallProtectionPayoff requires rainfall WeatherObservations or scalar value")

        raw_payout = evaluate_parametric_index(
            total_rain,
            payout_mode=self.payout_mode,
            trigger_direction=self.trigger_direction,
            payout_amount=self.payout_amount,
            trigger_level=self.trigger_level,
            exhaustion_level=self.exhaustion_level,
            step_tiers=self.step_tiers,
        )
        payout = apply_payout_limit(raw_payout, self.payout_limit)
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
            quantity=total_rain,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"accumulated_rainfall={format(total_rain.normalize(), 'f')}{self.target_unit}",),
        )
