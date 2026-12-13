"""Externally assigned regulatory instrument classifications."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import cast

from ....core.calendar.provenance import freeze_audit_value
from ....core.conventions.types import EffectivePeriod
from ..identifiers import _text

__all__ = [
    "RegulatoryClassification",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


@dataclass(frozen=True, slots=True)
class RegulatoryClassification:
    """Externally supplied regulatory classification tag (e.g. CFI, UPI, RTS2, CFTC class)."""

    scheme_id: str
    classification_code: str
    sub_classification: str | None = None
    jurisdiction_code: str | None = None
    effective_period: EffectivePeriod | None = None
    provider_id: str | None = None
    version: str | None = None
    attributes: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "scheme_id", _text(self.scheme_id, "scheme_id"))
        object.__setattr__(self, "classification_code", _text(self.classification_code, "classification_code"))
        object.__setattr__(self, "sub_classification", _opt_text(self.sub_classification, "sub_classification"))
        jc = _opt_text(self.jurisdiction_code, "jurisdiction_code")
        object.__setattr__(self, "jurisdiction_code", jc.upper() if jc is not None else None)
        if self.effective_period is not None and not isinstance(self.effective_period, EffectivePeriod):
            raise TypeError("effective_period must be an EffectivePeriod")
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        if not isinstance(self.attributes, Mapping):
            raise TypeError("attributes must be a Mapping")
        object.__setattr__(
            self,
            "attributes",
            cast(Mapping[str, object], freeze_audit_value(self.attributes)),
        )
