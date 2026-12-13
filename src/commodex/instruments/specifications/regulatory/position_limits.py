"""Externally supplied regulatory position-limit regime references."""

from __future__ import annotations

from dataclasses import dataclass

from ....core.conventions.types import EffectivePeriod
from ..identifiers import _text
from ..trading.position_limits import PositionLimitReference
from .jurisdiction import ExemptionReference

__all__ = [
    "PositionLimitReference",
    "RegulatoryPositionLimitSpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True)
class RegulatoryPositionLimitSpecification:
    """Data socket referencing externally supplied regulatory position-limit rules."""

    regime_id: str
    limit_references: tuple[PositionLimitReference, ...] = ()
    jurisdiction_code: str | None = None
    spot_month_rule_id: str | None = None
    all_months_rule_id: str | None = None
    accountability_level_rule_id: str | None = None
    effective_period: EffectivePeriod | None = None
    exemptions: tuple[ExemptionReference, ...] = ()
    provider_id: str | None = None
    rule_version: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "regime_id", _text(self.regime_id, "regime_id"))
        refs = tuple(self.limit_references)
        if any(not isinstance(r, PositionLimitReference) for r in refs):
            raise TypeError("limit_references must contain PositionLimitReference instances")
        object.__setattr__(self, "limit_references", refs)
        jc = _opt_text(self.jurisdiction_code, "jurisdiction_code")
        object.__setattr__(self, "jurisdiction_code", jc.upper() if jc is not None else None)
        object.__setattr__(self, "spot_month_rule_id", _opt_text(self.spot_month_rule_id, "spot_month_rule_id"))
        object.__setattr__(self, "all_months_rule_id", _opt_text(self.all_months_rule_id, "all_months_rule_id"))
        object.__setattr__(
            self,
            "accountability_level_rule_id",
            _opt_text(self.accountability_level_rule_id, "accountability_level_rule_id"),
        )
        if self.effective_period is not None and not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        ex = tuple(self.exemptions)
        if any(not isinstance(e, ExemptionReference) for e in ex):
            raise TypeError("exemptions must contain ExemptionReference instances")
        object.__setattr__(self, "exemptions", ex)
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "rule_version", _opt_text(self.rule_version, "rule_version"))
