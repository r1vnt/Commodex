"""Declarative licence and usage metadata without automatic legal redistribution determinations (Section 40.2)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from .types import _freeze_meta, _opt_text

__all__ = (
    "UsageScopeTag",
    "LicenceMetadata",
)


class UsageScopeTag(StrEnum):
    """Declarative operational usage tags attached to provider/source licence metadata."""

    INTERNAL_VALUATION = "internal_valuation"
    CONTRACTUAL_SETTLEMENT = "contractual_settlement"
    RISK_REPORTING = "risk_reporting"
    RESEARCH = "research"
    INTERNAL_DISPLAY = "internal_display"
    EXTERNAL_DISTRIBUTION_REQUIRES_LEGAL_REVIEW = "external_distribution_requires_legal_review"
    CUSTOM = "custom"


@dataclass(frozen=True, slots=True, kw_only=True)
class LicenceMetadata:
    """Declarative licence and usage metadata record.

    Commodex stores licence references and usage tags for governance and audit
    traceability, but NEVER establishes legal redistribution permissions
    automatically (``legal_redistribution_determined`` is strictly ``False``).
    """

    licence_reference: str
    provider_id: str
    licence_name: str | None = None
    contract_reference: str | None = None
    usage_tags: tuple[UsageScopeTag, ...] = ()
    attribution_required: bool = True
    redistribution_note: str | None = None
    legal_redistribution_determined: bool = False
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "licence_reference", _text(self.licence_reference, "licence_reference"))
        object.__setattr__(self, "provider_id", _text(self.provider_id, "provider_id"))
        object.__setattr__(self, "licence_name", _opt_text(self.licence_name, "licence_name"))
        object.__setattr__(self, "contract_reference", _opt_text(self.contract_reference, "contract_reference"))
        tags = tuple(
            t if isinstance(t, UsageScopeTag) else UsageScopeTag(str(t))
            for t in self.usage_tags
        )
        object.__setattr__(self, "usage_tags", tags)
        if not isinstance(self.attribution_required, bool):
            raise TypeError("attribution_required must be a bool")
        object.__setattr__(self, "redistribution_note", _opt_text(self.redistribution_note, "redistribution_note"))
        if self.legal_redistribution_determined is not False:
            raise ValueError(
                "Commodex records declarative licence metadata only and does not establish "
                "legal redistribution permissions automatically (legal_redistribution_determined must be False)"
            )
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))
