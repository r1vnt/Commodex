"""Generic temperature index option (HDD, CDD, CAT, or GDD call/put) (Section 24.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...observables.weather.enums import TemperatureMethodology, TemperatureUnit
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType, PayoffRight
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseWeatherPayoff,
    WeatherPayoffStructure,
    apply_weather_cap_floor,
    evaluate_weather_structure,
    resolve_weather_payload,
)
from .cat import compute_cat_index
from .cdd import compute_cdd_index
from .growing_degree_days import compute_gdd_index
from .hdd import compute_hdd_index
from .temperature_swap import TemperatureIndexKind

__all__ = ("TemperatureOptionPayoff",)


@dataclass(frozen=True, kw_only=True)
class TemperatureOptionPayoff(BaseWeatherPayoff):
    """Temperature index call/put option ``M * max(±(Index - K), 0)`` with optional payout cap."""

    observations_key: str
    index_kind: TemperatureIndexKind
    option_type: PayoffRight
    temperature_unit: TemperatureUnit
    strike: Decimal
    base_temperature: Decimal | None = None
    methodology: TemperatureMethodology | None = None
    upper_cap_temperature: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "observations_key", _text(self.observations_key, "observations_key"))
        ik = (
            self.index_kind
            if isinstance(self.index_kind, TemperatureIndexKind)
            else TemperatureIndexKind(str(self.index_kind))
        )
        object.__setattr__(self, "index_kind", ik)
        ot = self.option_type if isinstance(self.option_type, PayoffRight) else PayoffRight(str(self.option_type))
        object.__setattr__(self, "option_type", ot)
        tu = (
            self.temperature_unit
            if isinstance(self.temperature_unit, TemperatureUnit)
            else TemperatureUnit(str(self.temperature_unit))
        )
        object.__setattr__(self, "temperature_unit", tu)
        object.__setattr__(self, "strike", _exact_decimal(self.strike, "strike"))
        if self.base_temperature is not None:
            object.__setattr__(self, "base_temperature", _exact_decimal(self.base_temperature, "base_temperature"))
        if self.methodology is not None:
            m = (
                self.methodology
                if isinstance(self.methodology, TemperatureMethodology)
                else TemperatureMethodology(str(self.methodology))
            )
            object.__setattr__(self, "methodology", m)
        if self.upper_cap_temperature is not None:
            object.__setattr__(
                self, "upper_cap_temperature", _exact_decimal(self.upper_cap_temperature, "upper_cap_temperature")
            )
        if ik in (TemperatureIndexKind.HDD, TemperatureIndexKind.CDD, TemperatureIndexKind.GDD):
            if self.base_temperature is None or self.methodology is None:
                raise ValueError(
                    f"TemperatureOptionPayoff with index_kind={ik.value!r} requires explicit base_temperature and methodology"
                )

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.observations_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:temp_obs",
                dependency_kind="weather_observable",
                target_reference=self.observations_key,
            ),
        )

    def _compute_index(self, raw: Any) -> Decimal:
        if self.index_kind is TemperatureIndexKind.CAT:
            return compute_cat_index(
                raw,
                target_unit=self.temperature_unit,
                resolution_config=self.resolution_config,
            )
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

        idx_val = self._compute_index(raw)
        structure = WeatherPayoffStructure.CALL if self.option_type is PayoffRight.CALL else WeatherPayoffStructure.PUT
        gross = evaluate_weather_structure(idx_val, self.strike, self.tick_size, structure)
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
                f"index_kind={self.index_kind.value}",
                f"option_type={self.option_type.value}",
                f"index_value={format(idx_val.normalize(), 'f')}",
            ),
        )
