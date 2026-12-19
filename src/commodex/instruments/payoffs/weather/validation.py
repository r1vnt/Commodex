"""Structural validation for weather payoffs (Section 24)."""

from __future__ import annotations

from dataclasses import dataclass

from .base import BaseWeatherPayoff

__all__ = (
    "WeatherPayoffValidationIssue",
    "WeatherPayoffValidationReport",
    "validate_weather_payoff",
)


@dataclass(frozen=True, slots=True)
class WeatherPayoffValidationIssue:
    code: str
    message: str
    severity: str = "error"


@dataclass(frozen=True, slots=True)
class WeatherPayoffValidationReport:
    payoff_id: str
    issues: tuple[WeatherPayoffValidationIssue, ...] = ()

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "error" for i in self.issues)


def validate_weather_payoff(payoff: BaseWeatherPayoff, *, raise_on_error: bool = False) -> WeatherPayoffValidationReport:
    if not isinstance(payoff, BaseWeatherPayoff):
        raise TypeError("validate_weather_payoff expects a BaseWeatherPayoff instance")
    issues: list[WeatherPayoffValidationIssue] = []
    try:
        payoff.validate()
    except Exception as exc:  # noqa: BLE001
        issues.append(WeatherPayoffValidationIssue("VALIDATION_ERROR", str(exc)))
    report = WeatherPayoffValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        raise ValueError("; ".join(i.message for i in report.issues if i.severity == "error"))
    return report
