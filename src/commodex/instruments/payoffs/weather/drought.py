"""Drought index protection payoff (SPI, SPEI, PDSI, SMDI, or custom drought index) (Section 24.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...observables.weather.enums import DroughtIndexKind
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseWeatherPayoff,
    WeatherPayoffStructure,
    apply_station_rules,
    apply_weather_cap_floor,
    evaluate_weather_structure,
    extract_index_or_observations,
    resolve_weather_payload,
)

__all__ = ("DroughtProtectionPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class DroughtProtectionPayoff(BaseWeatherPayoff):
    """Drought protection payoff referencing a specified drought index (e.g. negative SPI/SPEI put)."""

    observations_key: str
    drought_index_kind: DroughtIndexKind
    strike: Decimal  # e.g. -1.5 SPI threshold; negative strikes explicitly supported
    structure: WeatherPayoffStructure = WeatherPayoffStructure.PUT

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "observations_key", _text(self.observations_key, "observations_key"))
        dk = (
            self.drought_index_kind
            if isinstance(self.drought_index_kind, DroughtIndexKind)
            else DroughtIndexKind(str(self.drought_index_kind))
        )
        object.__setattr__(self, "drought_index_kind", dk)
        object.__setattr__(self, "strike", _exact_decimal(self.strike, "strike"))
        st = (
            self.structure
            if isinstance(self.structure, WeatherPayoffStructure)
            else WeatherPayoffStructure(str(self.structure))
        )
        object.__setattr__(self, "structure", st)

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.observations_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:drought_index",
                dependency_kind="weather_observable",
                target_reference=self.observations_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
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
            idx_val = scalar
        elif obs_seq is not None:
            filtered = apply_station_rules(obs_seq, self.resolution_config)
            if not filtered:
                raise ValueError("Drought observations cannot be empty")
            idx_val = sum((o.value for o in filtered), _ZERO) / Decimal(len(filtered))
        else:
            raise TypeError("DroughtProtectionPayoff requires WeatherObservations or a scalar drought index")

        gross = evaluate_weather_structure(idx_val, self.strike, self.tick_size, self.structure)
        bounded = apply_weather_cap_floor(gross, cap_amount=self.cap_amount, floor_amount=self.floor_amount)
        signed = apply_rounding(
            bounded * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=idx_val,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"drought_index_kind={self.drought_index_kind.value}",
                f"drought_index={format(idx_val.normalize(), 'f')}",
            ),
        )
