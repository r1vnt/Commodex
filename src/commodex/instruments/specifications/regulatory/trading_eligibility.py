"""Externally supplied product trading eligibility and restriction metadata."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ....core.conventions.types import EffectivePeriod
from ..identifiers import _text
from .jurisdiction import ExemptionReference

__all__ = [
    "TradingEligibilitySpecification",
    "TradingRestrictionReference",
    "TradingRestrictionType",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


class TradingRestrictionType(StrEnum):
    """Categories of externally supplied product trading restrictions."""

    VENUE_MANDATE = "venue_mandate"
    PARTICIPANT_CATEGORY = "participant_category"
    JURISDICTION_RESTRICTION = "jurisdiction_restriction"
    RETAIL_PROHIBITION = "retail_prohibition"
    POSITION_REDUCTION_ONLY = "position_reduction_only"
    CUSTOM = "custom"


@dataclass(frozen=True, slots=True)
class TradingRestrictionReference:
    """Single externally supplied product trading restriction reference."""

    restriction_id: str
    restriction_type: TradingRestrictionType | str = TradingRestrictionType.CUSTOM
    jurisdiction_code: str | None = None
    description: str = ""
    effective_period: EffectivePeriod | None = None
    provider_id: str | None = None
    rule_version: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "restriction_id", _text(self.restriction_id, "restriction_id"))
        object.__setattr__(self, "restriction_type", TradingRestrictionType(self.restriction_type))
        jc = _opt_text(self.jurisdiction_code, "jurisdiction_code")
        object.__setattr__(self, "jurisdiction_code", jc.upper() if jc is not None else None)
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        if self.effective_period is not None and not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "rule_version", _opt_text(self.rule_version, "rule_version"))


@dataclass(frozen=True, slots=True)
class TradingEligibilitySpecification:
    """Data socket for externally supplied product trading eligibility and restrictions."""

    permitted_participant_categories: tuple[str, ...] = ()
    restricted_jurisdictions: tuple[str, ...] = ()
    restrictions: tuple[TradingRestrictionReference, ...] = ()
    venue_trading_mandate_regime: str | None = None
    effective_period: EffectivePeriod | None = None
    exemptions: tuple[ExemptionReference, ...] = ()
    provider_id: str | None = None
    rule_version: str | None = None

    def __post_init__(self) -> None:
        cats = tuple(
            dict.fromkeys(_text(c, "permitted_participant_categories[]") for c in self.permitted_participant_categories)
        )
        rj = tuple(
            dict.fromkeys(_text(j, "restricted_jurisdictions[]").upper() for j in self.restricted_jurisdictions)
        )
        restr = tuple(self.restrictions)
        if any(not isinstance(r, TradingRestrictionReference) for r in restr):
            raise TypeError("restrictions must contain TradingRestrictionReference instances")
        object.__setattr__(self, "permitted_participant_categories", cats)
        object.__setattr__(self, "restricted_jurisdictions", rj)
        object.__setattr__(self, "restrictions", restr)
        object.__setattr__(
            self,
            "venue_trading_mandate_regime",
            _opt_text(self.venue_trading_mandate_regime, "venue_trading_mandate_regime"),
        )
        if self.effective_period is not None and not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        ex = tuple(self.exemptions)
        if any(not isinstance(e, ExemptionReference) for e in ex):
            raise TypeError("exemptions must contain ExemptionReference instances")
        object.__setattr__(self, "exemptions", ex)
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "rule_version", _opt_text(self.rule_version, "rule_version"))
