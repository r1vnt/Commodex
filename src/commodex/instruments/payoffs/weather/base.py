"""Shared immutable base and observables/weather resolution helpers for weather payoffs (Section 24).

Never hardcodes reference temperatures, station-selection rules, or daily averaging methods.
Delegates observation aggregation, unit conversion, station substitution, and quality checks
directly to ``instruments/observables/weather/``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...observables.weather.enums import StationSubstitutionReason
from ...observables.weather.quality_flags import is_settlement_grade
from ...observables.weather.station_substitution import (
    StationSubstitutionRule,
    apply_station_substitution,
)
from ...observables.weather.types import DegreeDayObservation, WeatherObservation
from ...observables.weather.weather_indices import WeatherIndexObservation
from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..linear.base import RoundingConfig, _normalize_ccy, validate_contract_multiplier
from ..primitives.types import _exact_decimal
from ..vanilla.base import OptionPositionSide

__all__ = (
    "WeatherPayoffStructure",
    "WeatherObservationResolutionConfig",
    "resolve_weather_payload",
    "apply_station_rules",
    "evaluate_weather_structure",
    "apply_weather_cap_floor",
    "BaseWeatherPayoff",
)

_ZERO = Decimal("0")


class WeatherPayoffStructure(StrEnum):
    """Standard linear or option payoff profile applied to a resolved weather index."""

    SWAP = "swap"  # M * (Index - K)
    CALL = "call"  # M * max(Index - K, 0)
    PUT = "put"  # M * max(K - Index, 0)


@dataclass(frozen=True, slots=True, kw_only=True)
class WeatherObservationResolutionConfig:
    """Explicit contractual weather-data resolution policy (station, substitution, quality, forecast guard)."""

    station_reference: str | None = None
    substitution_rules: tuple[StationSubstitutionRule, ...] = ()
    allow_forecasts: bool = False
    require_settlement_grade: bool = True

    def __post_init__(self) -> None:
        if self.station_reference is not None:
            object.__setattr__(self, "station_reference", _text(self.station_reference, "station_reference"))
        rules = tuple(self.substitution_rules)
        for r in rules:
            if not isinstance(r, StationSubstitutionRule):
                raise TypeError("substitution_rules must contain StationSubstitutionRule instances")
        object.__setattr__(self, "substitution_rules", rules)
        if not isinstance(self.allow_forecasts, bool) or not isinstance(self.require_settlement_grade, bool):
            raise TypeError("allow_forecasts and require_settlement_grade must be bool")


def resolve_weather_payload(context: Any, key: str) -> tuple[Any, bool]:
    """Retrieve a weather observation, sequence of observations, index, or exact Decimal from context."""
    if context is None:
        return None, False
    if isinstance(context, Mapping):
        if key in context and context[key] is not None:
            return context[key], True
        return None, False
    if hasattr(context, "get_observation_value"):
        val, ok, _ = context.get_observation_value(key)
        if ok and val is not None:
            return val, True
    params = getattr(context, "contractual_parameters", None)
    if params is not None:
        val = params.get(key)
        if val is not None:
            return val, True
    return None, False


def apply_station_rules(
    observations: Sequence[WeatherObservation],
    config: WeatherObservationResolutionConfig,
) -> tuple[WeatherObservation, ...]:
    """Enforce station selection, contractual backup substitution, forecast guard, and settlement-grade checks."""
    if not observations:
        return ()
    for obs in observations:
        if not isinstance(obs, WeatherObservation):
            raise TypeError(f"Expected WeatherObservation (got {type(obs).__name__})")
        if not config.allow_forecasts and obs.is_forecast:
            raise ValueError(
                f"Forecast weather observation {obs.observation_id!r} cannot be used without allow_forecasts=True"
            )

    if config.station_reference is None and not config.substitution_rules:
        if config.require_settlement_grade:
            for obs in observations:
                if not is_settlement_grade(obs):
                    raise ValueError(
                        f"Weather observation {obs.observation_id!r} failed settlement-grade quality check "
                        f"(flags={obs.quality_flags!r})"
                    )
        return tuple(observations)

    target_station = config.station_reference
    ordered_rules = sorted(config.substitution_rules, key=lambda r: r.priority)
    # Group by observation_date (or index if undated) to resolve primary vs backup per day
    grouped: dict[Any, list[WeatherObservation]] = {}
    for idx, obs in enumerate(observations):
        bucket = obs.observation_date if obs.observation_date is not None else ("__idx__", idx)
        grouped.setdefault(bucket, []).append(obs)

    resolved: list[WeatherObservation] = []
    for bucket, items in grouped.items():
        primary = [o for o in items if target_station is None or o.station_reference == target_station]
        usable_primary = [
            o for o in primary if (not config.require_settlement_grade or is_settlement_grade(o))
        ]
        if usable_primary:
            resolved.append(usable_primary[0])
            continue

        # Attempt contractual station substitution according to explicit rule priority
        substituted: WeatherObservation | None = None
        for rule in ordered_rules:
            if target_station is not None and rule.primary_station_id != target_station:
                continue
            backups = [
                o
                for o in items
                if o.station_reference == rule.backup_station_id
                and (not config.require_settlement_grade or is_settlement_grade(o))
            ]
            if backups:
                reason = (
                    StationSubstitutionReason.QUALITY_FLAG_REJECTED
                    if primary
                    else StationSubstitutionReason.PRIMARY_MISSING
                )
                rec = apply_station_substitution(
                    backups[0],
                    rule=rule,
                    observation_id=f"{backups[0].observation_id}:sub:{rule.rule_id}",
                    reason=reason,
                )
                substituted = rec.substituted_observation
                break

        if substituted is not None:
            resolved.append(substituted)
            continue

        if primary and config.require_settlement_grade:
            raise ValueError(
                f"Primary station {target_station!r} observation failed settlement-grade check with no valid backup"
            )
        raise ValueError(
            f"Missing weather observation for contractual station {target_station!r} on {bucket!r} with no valid backup"
        )

    return tuple(resolved)


def evaluate_weather_structure(
    index_value: Decimal,
    strike: Decimal,
    tick_size: Decimal,
    structure: WeatherPayoffStructure,
) -> Decimal:
    """Evaluate raw weather monetary payout ``M * f(Index, K)`` prior to cap/floor and side sign."""
    idx = _exact_decimal(index_value, "index_value")
    k = _exact_decimal(strike, "strike")
    m = _exact_decimal(tick_size, "tick_size")
    if structure is WeatherPayoffStructure.SWAP:
        return m * (idx - k)
    if structure is WeatherPayoffStructure.CALL:
        return m * max(idx - k, _ZERO)
    if structure is WeatherPayoffStructure.PUT:
        return m * max(k - idx, _ZERO)
    raise ValueError(f"Unsupported weather structure: {structure}")


def apply_weather_cap_floor(
    amount: Decimal,
    *,
    cap_amount: Decimal | None = None,
    floor_amount: Decimal | None = None,
) -> Decimal:
    """Apply optional contractual payout cap and/or floor to a weather monetary outcome."""
    out = _exact_decimal(amount, "amount")
    if cap_amount is not None:
        cap = _exact_decimal(cap_amount, "cap_amount")
        if out > cap:
            out = cap
    if floor_amount is not None:
        fl = _exact_decimal(floor_amount, "floor_amount")
        if out < fl:
            out = fl
    return out


def extract_index_or_observations(
    raw: Any,
) -> tuple[Decimal | None, Sequence[WeatherObservation] | None, Sequence[DegreeDayObservation] | None]:
    """Classify a resolved payload into scalar index value, WeatherObservation sequence, or DegreeDayObservation sequence."""
    if isinstance(raw, WeatherIndexObservation):
        return raw.value, None, None
    if isinstance(raw, WeatherObservation):
        return None, (raw,), None
    if isinstance(raw, DegreeDayObservation):
        return None, None, (raw,)
    if isinstance(raw, (Decimal, int, str)) and not isinstance(raw, bool):
        return _exact_decimal(raw, "weather_index"), None, None
    if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        items = tuple(raw)
        if not items:
            return None, (), None
        if all(isinstance(x, DegreeDayObservation) for x in items):
            return None, None, items
        if all(isinstance(x, WeatherObservation) for x in items):
            return None, items, None
        raise TypeError("Weather observation sequence must contain WeatherObservation or DegreeDayObservation instances")
    raise TypeError(f"Unsupported weather payload type: {type(raw).__name__}")


@dataclass(frozen=True, kw_only=True)
class BaseWeatherPayoff(NonLinearPayoff):
    """Common immutable base for all parametric and index-linked weather payoffs (Section 24)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.SCALAR, PayoffCapability.PATH_DEPENDENT}
    )

    currency: str
    tick_size: Decimal = Decimal("1")  # Monetary multiplier M per index point
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    cap_amount: Decimal | None = None
    floor_amount: Decimal | None = None
    resolution_config: WeatherObservationResolutionConfig = WeatherObservationResolutionConfig()
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        ts = _exact_decimal(self.tick_size, "tick_size")
        if ts < _ZERO:
            raise ValueError(f"tick_size must be >= 0 (got {ts})")
        object.__setattr__(self, "tick_size", ts)
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)
        cap = _exact_decimal(self.cap_amount, "cap_amount") if self.cap_amount is not None else None
        fl = _exact_decimal(self.floor_amount, "floor_amount") if self.floor_amount is not None else None
        if cap is not None and fl is not None and fl > cap:
            raise ValueError(f"floor_amount ({fl}) cannot exceed cap_amount ({cap})")
        object.__setattr__(self, "cap_amount", cap)
        object.__setattr__(self, "floor_amount", fl)
        if not isinstance(self.resolution_config, WeatherObservationResolutionConfig):
            raise TypeError("resolution_config must be a WeatherObservationResolutionConfig")
