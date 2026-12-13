"""Externally supplied jurisdiction and regulatory exemption references."""

from __future__ import annotations

from dataclasses import dataclass

from ....core.conventions.types import EffectivePeriod
from ..identifiers import _text

__all__ = [
    "ExemptionReference",
    "JurisdictionReference",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True)
class JurisdictionReference:
    """Externally supplied regulatory jurisdiction and regime context."""

    jurisdiction_code: str
    regime_id: str | None = None
    authority_id: str | None = None
    effective_period: EffectivePeriod | None = None
    rule_version: str | None = None
    provider_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "jurisdiction_code", _text(self.jurisdiction_code, "jurisdiction_code").upper())
        object.__setattr__(self, "regime_id", _opt_text(self.regime_id, "regime_id"))
        object.__setattr__(self, "authority_id", _opt_text(self.authority_id, "authority_id"))
        if self.effective_period is not None and not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        object.__setattr__(self, "rule_version", _opt_text(self.rule_version, "rule_version"))
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))


@dataclass(frozen=True, slots=True)
class ExemptionReference:
    """Externally supplied regulatory exemption identifier (never inferred automatically)."""

    exemption_id: str
    regime_id: str | None = None
    jurisdiction_code: str | None = None
    effective_period: EffectivePeriod | None = None
    provider_id: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "exemption_id", _text(self.exemption_id, "exemption_id"))
        object.__setattr__(self, "regime_id", _opt_text(self.regime_id, "regime_id"))
        jc = _opt_text(self.jurisdiction_code, "jurisdiction_code")
        object.__setattr__(self, "jurisdiction_code", jc.upper() if jc is not None else None)
        if self.effective_period is not None and not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        if not isinstance(self.notes, str):
            raise TypeError("notes must be a string")
