"""Parametric temperature protection (heatwave/freeze/degree-day coverage) via observables/weather (Section 27)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...observables.weather.enums import TemperatureMethodology, TemperatureUnit
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from ..weather.base import WeatherObservationResolutionConfig, resolve_weather_payload
from ..weather.cat import compute_cat_index
from ..weather.cdd import compute_cdd_index
from ..weather.growing_degree_days import compute_gdd_index
from ..weather.hdd import compute_hdd_index
from ..weather.temperature_swap import TemperatureIndexKind
from .base import BaseInsurancePayoff, ExternalClaimEligibility, resolve_external_claim_eligibility
from .parametric import (
    ParametricPayoutMode,
    ParametricStepTier,
    ParametricTriggerDirection,
    evaluate_parametric_index,
)
from .payout_limit import apply_payout_limit

__all__ = ("TemperatureProtectionPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class TemperatureProtectionPayoff(BaseInsurancePayoff):
    """Parametric temperature/degree-day protection delegating index computation to ``payoffs/weather``."""

    observations_key: str
    index_kind: TemperatureIndexKind
    temperature_unit: TemperatureUnit
    payout_amount: Decimal
    base_temperature: Decimal | None = None
    methodology: TemperatureMethodology | None = None
    upper_cap_temperature: Decimal | None = None
    payout_mode: ParametricPayoutMode = ParametricPayoutMode.GRADUATED_LINEAR
    trigger_direction: ParametricTriggerDirection = ParametricTriggerDirection.ABOVE
    trigger_level: Decimal | None = None
    exhaustion_level: Decimal | None = None
    step_tiers: tuple[ParametricStepTier, ...] = ()
    payout_limit: Decimal | None = None
    resolution_config: WeatherObservationResolutionConfig = WeatherObservationResolutionConfig()

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "observations_key", _text(self.observations_key, "observations_key"))
        ik = (
            self.index_kind
            if isinstance(self.index_kind, TemperatureIndexKind)
            else TemperatureIndexKind(str(self.index_kind))
        )
        tu = (
            self.temperature_unit
            if isinstance(self.temperature_unit, TemperatureUnit)
            else TemperatureUnit(str(self.temperature_unit))
        )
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
        object.__setattr__(self, "index_kind", ik)
        object.__setattr__(self, "temperature_unit", tu)
        object.__setattr__(self, "payout_mode", pm)
        object.__setattr__(self, "trigger_direction", td)
        pa = _exact_decimal(self.payout_amount, "payout_amount")
        if pa < _ZERO:
            raise ValueError("payout_amount must be >= 0")
        object.__setattr__(self, "payout_amount", pa)
        for attr in ("base_temperature", "upper_cap_temperature", "trigger_level", "exhaustion_level", "payout_limit"):
            v = getattr(self, attr)
            if v is not None:
                object.__setattr__(self, attr, _exact_decimal(v, attr))
        if self.methodology is not None:
            m = (
                self.methodology
                if isinstance(self.methodology, TemperatureMethodology)
                else TemperatureMethodology(str(self.methodology))
            )
            object.__setattr__(self, "methodology", m)
        if ik in (TemperatureIndexKind.HDD, TemperatureIndexKind.CDD, TemperatureIndexKind.GDD):
            if self.base_temperature is None or self.methodology is None:
                raise ValueError(
                    f"TemperatureProtectionPayoff with index_kind={ik.value!r} requires explicit base_temperature and methodology"
                )
        object.__setattr__(self, "step_tiers", tuple(self.step_tiers))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:temperature",
                dependency_kind="weather_observable",
                target_reference=self.observations_key,
            ),
        )

    def _compute_index(self, raw: Any) -> Decimal:
        if self.index_kind is TemperatureIndexKind.CAT:
            return compute_cat_index(raw, target_unit=self.temperature_unit, resolution_config=self.resolution_config)
        assert self.base_temperature is not None and self.methodology is not None
        if self.index_kind is TemperatureIndexKind.HDD:
            return compute_hdd_index(
                raw,
                base_temperature=self.base_temperature,
                base_unit=self.temperature_unit,
                methodology=self.methodology,
                resolution_config=self.resolution_config,
            )
        if self.index_kind is TemperatureIndexKind.CDD:
            return compute_cdd_index(
                raw,
                base_temperature=self.base_temperature,
                base_unit=self.temperature_unit,
                methodology=self.methodology,
                resolution_config=self.resolution_config,
            )
        return compute_gdd_index(
            raw,
            base_temperature=self.base_temperature,
            base_unit=self.temperature_unit,
            methodology=self.methodology,
            upper_cap_temperature=self.upper_cap_temperature,
            resolution_config=self.resolution_config,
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

        idx = self._compute_index(raw)
        raw_payout = evaluate_parametric_index(
            idx,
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
            quantity=idx,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"index_kind={self.index_kind.value}",
                f"temperature_index={format(idx.normalize(), 'f')}",
            ),
        )
