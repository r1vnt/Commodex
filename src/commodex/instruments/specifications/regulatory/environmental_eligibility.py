"""Externally supplied environmental scheme, allowance, and certificate metadata."""

from __future__ import annotations

from dataclasses import dataclass

from ....core.conventions.types import EffectivePeriod
from ..identifiers import _text

__all__ = [
    "EnvironmentalSchemeSpecification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True)
class EnvironmentalSchemeSpecification:
    """Data socket for externally supplied carbon, offset, or renewable certificate schemes."""

    scheme_id: str
    instrument_category: str | None = None
    registry_id: str | None = None
    jurisdiction_code: str | None = None
    eligible_vintages: tuple[int, ...] = ()
    eligible_compliance_periods: tuple[str, ...] = ()
    methodology_ids: tuple[str, ...] = ()
    effective_period: EffectivePeriod | None = None
    provider_id: str | None = None
    rule_version: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "scheme_id", _text(self.scheme_id, "scheme_id"))
        object.__setattr__(self, "instrument_category", _opt_text(self.instrument_category, "instrument_category"))
        object.__setattr__(self, "registry_id", _opt_text(self.registry_id, "registry_id"))
        jc = _opt_text(self.jurisdiction_code, "jurisdiction_code")
        object.__setattr__(self, "jurisdiction_code", jc.upper() if jc is not None else None)

        vintages: list[int] = []
        for v in self.eligible_vintages:
            if isinstance(v, bool) or not isinstance(v, int) or v < 1900 or v > 9999:
                raise ValueError(f"eligible_vintages must contain 4-digit calendar years, got {v!r}")
            if v not in vintages:
                vintages.append(v)
        object.__setattr__(self, "eligible_vintages", tuple(sorted(vintages)))
        object.__setattr__(
            self,
            "eligible_compliance_periods",
            tuple(dict.fromkeys(_text(p, "eligible_compliance_periods[]") for p in self.eligible_compliance_periods)),
        )
        object.__setattr__(
            self,
            "methodology_ids",
            tuple(dict.fromkeys(_text(m, "methodology_ids[]") for m in self.methodology_ids)),
        )
        if self.effective_period is not None and not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "rule_version", _opt_text(self.rule_version, "rule_version"))
