"""Lightweight, externally supplied regulatory metadata container for instrument specifications.

Acts strictly as a data socket for downstream compliance infrastructure and never
determines legal compliance automatically.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import cast

from ....core.calendar.provenance import freeze_audit_value
from ....core.conventions.types import EffectivePeriod
from ..identifiers import _text
from .classification import RegulatoryClassification
from .clearing_eligibility import ClearingEligibilitySpecification
from .environmental_eligibility import EnvironmentalSchemeSpecification
from .jurisdiction import ExemptionReference, JurisdictionReference
from .position_limits import RegulatoryPositionLimitSpecification
from .reporting import ReportingEligibilitySpecification
from .trading_eligibility import TradingEligibilitySpecification
from .validation import validate_regulatory_specification

__all__ = [
    "RegulatorySpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True, kw_only=True)
class RegulatorySpecification:
    """Immutable data socket holding externally supplied regulatory metadata for a product."""

    jurisdictions: tuple[JurisdictionReference, ...] = ()
    classifications: tuple[RegulatoryClassification, ...] = ()
    reporting: tuple[ReportingEligibilitySpecification, ...] = ()
    clearing_eligibility: tuple[ClearingEligibilitySpecification, ...] = ()
    trading_eligibility: TradingEligibilitySpecification | None = None
    position_limits: tuple[RegulatoryPositionLimitSpecification, ...] = ()
    environmental_schemes: tuple[EnvironmentalSchemeSpecification, ...] = ()
    exemptions: tuple[ExemptionReference, ...] = ()
    effective_period: EffectivePeriod | None = None
    provider_id: str | None = None
    rule_version: str | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for attr in (
            "jurisdictions",
            "classifications",
            "reporting",
            "clearing_eligibility",
            "position_limits",
            "environmental_schemes",
            "exemptions",
        ):
            object.__setattr__(self, attr, tuple(getattr(self, attr)))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "rule_version", _opt_text(self.rule_version, "rule_version"))
        if not isinstance(self.metadata, Mapping):
            raise TypeError("metadata must be a Mapping")
        object.__setattr__(self, "metadata", cast(Mapping[str, object], freeze_audit_value(self.metadata)))
        self.validate()

    def validate(self) -> None:
        validate_regulatory_specification(self)

    def is_effective_on(self, day: date) -> bool:
        """Check whether this regulatory metadata record's effective period covers ``day``."""
        if type(day) is not date:
            raise TypeError("day must be an exact date")
        if self.effective_period is None:
            return True
        return self.effective_period.contains(day)

    @property
    def jurisdiction_codes(self) -> tuple[str, ...]:
        codes: list[str] = [j.jurisdiction_code for j in self.jurisdictions]
        for group in (
            self.classifications,
            self.reporting,
            self.clearing_eligibility,
            self.position_limits,
            self.environmental_schemes,
            self.exemptions,
        ):
            for item in group:
                if item.jurisdiction_code is not None:
                    codes.append(item.jurisdiction_code)
        return tuple(dict.fromkeys(codes))

    @property
    def referenced_regimes(self) -> tuple[str, ...]:
        regimes: list[str] = []
        for j in self.jurisdictions:
            if j.regime_id is not None:
                regimes.append(j.regime_id)
        for rep in self.reporting:
            regimes.append(rep.regime_id)
        for clr in self.clearing_eligibility:
            if clr.regime_id is not None:
                regimes.append(clr.regime_id)
        for pl in self.position_limits:
            regimes.append(pl.regime_id)
        if self.trading_eligibility and self.trading_eligibility.venue_trading_mandate_regime:
            regimes.append(self.trading_eligibility.venue_trading_mandate_regime)
        return tuple(dict.fromkeys(regimes))

    @property
    def all_exemptions(self) -> tuple[ExemptionReference, ...]:
        ex: list[ExemptionReference] = list(self.exemptions)
        for rep in self.reporting:
            ex.extend(rep.exemptions)
        for clr in self.clearing_eligibility:
            ex.extend(clr.exemptions)
        if self.trading_eligibility is not None:
            ex.extend(self.trading_eligibility.exemptions)
        for pl in self.position_limits:
            ex.extend(pl.exemptions)
        return tuple(dict.fromkeys(ex))
