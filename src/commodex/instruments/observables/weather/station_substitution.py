"""Contractual backup weather station substitution with explicit provenance (Section 24.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...specifications.identifiers import _text
from ..enums import ObservationOrigin
from .enums import StationSubstitutionReason, WeatherQualityFlag
from .types import WeatherObservation, _exact_decimal

__all__ = (
    "StationSubstitutionRule",
    "StationSubstitutionRecord",
    "apply_station_substitution",
)

_ZERO = Decimal("0")
_ONE = Decimal("1")


@dataclass(frozen=True, slots=True, kw_only=True)
class StationSubstitutionRule:
    """Contractual fallback rule mapping a primary station to a backup station with optional bias adjustment."""

    rule_id: str
    primary_station_id: str
    backup_station_id: str
    additive_offset: Decimal = _ZERO
    multiplicative_scale: Decimal = _ONE
    priority: int = 1

    def __post_init__(self) -> None:
        object.__setattr__(self, "rule_id", _text(self.rule_id, "rule_id"))
        primary = _text(self.primary_station_id, "primary_station_id")
        backup = _text(self.backup_station_id, "backup_station_id")
        if primary == backup:
            raise ValueError("backup_station_id must differ from primary_station_id")
        object.__setattr__(self, "primary_station_id", primary)
        object.__setattr__(self, "backup_station_id", backup)
        object.__setattr__(self, "additive_offset", _exact_decimal(self.additive_offset, "additive_offset"))
        object.__setattr__(self, "multiplicative_scale", _exact_decimal(self.multiplicative_scale, "multiplicative_scale"))
        if isinstance(self.priority, bool) or not isinstance(self.priority, int) or self.priority <= 0:
            raise ValueError("priority must be a positive integer")


@dataclass(frozen=True, slots=True, kw_only=True)
class StationSubstitutionRecord:
    """Audit record documenting a backup station substitution applied to a contractual observation."""

    substituted_observation: WeatherObservation
    primary_station_id: str
    backup_station_id: str
    backup_observation_id: str
    rule_id: str
    reason: StationSubstitutionReason


def apply_station_substitution(
    backup_observation: WeatherObservation,
    *,
    rule: StationSubstitutionRule,
    observation_id: str,
    reason: StationSubstitutionReason | str = StationSubstitutionReason.PRIMARY_MISSING,
) -> StationSubstitutionRecord:
    """Produce a substituted :class:`WeatherObservation` tagged ``SUBSTITUTED_STATION`` with full provenance."""
    if not isinstance(backup_observation, WeatherObservation):
        raise TypeError("backup_observation must be a WeatherObservation")
    if not isinstance(rule, StationSubstitutionRule):
        raise TypeError("rule must be a StationSubstitutionRule")
    if backup_observation.station_reference != rule.backup_station_id:
        raise ValueError(
            f"backup_observation station ({backup_observation.station_reference!r}) does not match "
            f"rule.backup_station_id ({rule.backup_station_id!r})"
        )

    sub_reason = reason if isinstance(reason, StationSubstitutionReason) else StationSubstitutionReason(str(reason))
    adjusted_value = backup_observation.value * rule.multiplicative_scale + rule.additive_offset
    flags = tuple(
        dict.fromkeys((*backup_observation.quality_flags, WeatherQualityFlag.SUBSTITUTED_STATION))
    )
    meta = dict(backup_observation.metadata)
    meta.update(
        {
            "substitution_rule_id": rule.rule_id,
            "substitution_reason": sub_reason.value,
            "backup_station_id": rule.backup_station_id,
            "backup_observation_id": backup_observation.observation_id,
            "additive_offset": str(rule.additive_offset),
            "multiplicative_scale": str(rule.multiplicative_scale),
        }
    )

    substituted = WeatherObservation(
        observation_id=observation_id,
        station_reference=rule.primary_station_id,
        variable=backup_observation.variable,
        value=adjusted_value,
        unit=backup_observation.unit,
        observation_interval=backup_observation.observation_interval,
        observation_timestamp=backup_observation.observation_timestamp,
        observation_date=backup_observation.observation_date,
        measurement_method=backup_observation.measurement_method,
        quality_flags=flags,
        source_reference=backup_observation.source_reference,
        revision=backup_observation.revision,
        is_forecast=backup_observation.is_forecast,
        origin=ObservationOrigin.CALCULATED,
        status=backup_observation.status,
        published_at=backup_observation.published_at,
        metadata=meta,
    )
    return StationSubstitutionRecord(
        substituted_observation=substituted,
        primary_station_id=rule.primary_station_id,
        backup_station_id=rule.backup_station_id,
        backup_observation_id=backup_observation.observation_id,
        rule_id=rule.rule_id,
        reason=sub_reason,
    )
