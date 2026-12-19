"""Observation source descriptor models (Section 40)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from .types import _freeze_meta, _opt_text

__all__ = ("ObservationSource",)


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationSource:
    """Identifies the specific feed, publication, venue, or system from which an observation originated."""

    source_reference: str
    provider_id: str
    source_version: str | None = None
    channel: str | None = None
    publication_name: str | None = None
    jurisdiction: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "source_reference", _text(self.source_reference, "source_reference"))
        object.__setattr__(self, "provider_id", _text(self.provider_id, "provider_id"))
        object.__setattr__(self, "source_version", _opt_text(self.source_version, "source_version"))
        object.__setattr__(self, "channel", _opt_text(self.channel, "channel"))
        object.__setattr__(self, "publication_name", _opt_text(self.publication_name, "publication_name"))
        object.__setattr__(self, "jurisdiction", _opt_text(self.jurisdiction, "jurisdiction"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))
