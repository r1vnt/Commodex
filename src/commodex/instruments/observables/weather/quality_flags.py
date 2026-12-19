"""Weather observation quality-flag evaluation and settlement-grade checks (Section 24.2)."""

from __future__ import annotations

from dataclasses import dataclass

from .enums import WeatherQualityFlag
from .types import WeatherObservation

__all__ = (
    "BLOCKING_QUALITY_FLAGS",
    "WARNING_QUALITY_FLAGS",
    "QualityFlagAssessment",
    "assess_weather_quality_flags",
    "is_settlement_grade",
)

BLOCKING_QUALITY_FLAGS: frozenset[WeatherQualityFlag] = frozenset(
    {
        WeatherQualityFlag.SENSOR_FAULT,
        WeatherQualityFlag.MISSING,
        WeatherQualityFlag.OUT_OF_RANGE,
    }
)

WARNING_QUALITY_FLAGS: frozenset[WeatherQualityFlag] = frozenset(
    {
        WeatherQualityFlag.PRELIMINARY,
        WeatherQualityFlag.SUSPECT,
        WeatherQualityFlag.ESTIMATED,
        WeatherQualityFlag.INTERPOLATED,
        WeatherQualityFlag.SUBSTITUTED_STATION,
    }
)


@dataclass(frozen=True, slots=True, kw_only=True)
class QualityFlagAssessment:
    """Summary of meteorological quality flags on a :class:`WeatherObservation`."""

    observation_id: str
    is_settlement_grade: bool
    blocking_flags: tuple[WeatherQualityFlag, ...] = ()
    warning_flags: tuple[WeatherQualityFlag, ...] = ()


def assess_weather_quality_flags(
    obs: WeatherObservation,
    *,
    allow_substituted: bool = True,
    allow_preliminary: bool = False,
    allow_estimated: bool = False,
) -> QualityFlagAssessment:
    """Assess whether ``obs`` is suitable for contractual weather settlement under explicit flag policies."""
    if not isinstance(obs, WeatherObservation):
        raise TypeError("obs must be a WeatherObservation")

    blocking: list[WeatherQualityFlag] = []
    warnings: list[WeatherQualityFlag] = []

    for flag in obs.quality_flags:
        if flag in BLOCKING_QUALITY_FLAGS:
            blocking.append(flag)
        elif flag is WeatherQualityFlag.PRELIMINARY:
            if not allow_preliminary:
                blocking.append(flag)
            else:
                warnings.append(flag)
        elif flag in (WeatherQualityFlag.ESTIMATED, WeatherQualityFlag.INTERPOLATED, WeatherQualityFlag.SUSPECT):
            if not allow_estimated:
                blocking.append(flag)
            else:
                warnings.append(flag)
        elif flag is WeatherQualityFlag.SUBSTITUTED_STATION:
            if not allow_substituted:
                blocking.append(flag)
            else:
                warnings.append(flag)

    return QualityFlagAssessment(
        observation_id=obs.observation_id,
        is_settlement_grade=(len(blocking) == 0 and not obs.is_forecast),
        blocking_flags=tuple(blocking),
        warning_flags=tuple(warnings),
    )


def is_settlement_grade(
    obs: WeatherObservation,
    *,
    allow_substituted: bool = True,
    allow_preliminary: bool = False,
    allow_estimated: bool = False,
) -> bool:
    """Return True if ``obs`` is a realised observation free of disqualifying quality flags."""
    return assess_weather_quality_flags(
        obs,
        allow_substituted=allow_substituted,
        allow_preliminary=allow_preliminary,
        allow_estimated=allow_estimated,
    ).is_settlement_grade
