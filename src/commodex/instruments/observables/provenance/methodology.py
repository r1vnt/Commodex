"""Methodology reference and versioning metadata (Section 40)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from types import MappingProxyType
from typing import Any

from ...specifications.identifiers import _text
from .types import _freeze_meta, _opt_text

__all__ = ("MethodologyMetadata",)


@dataclass(frozen=True, slots=True, kw_only=True)
class MethodologyMetadata:
    """Versioned reference to the benchmark, metering, or calculation methodology behind an observation."""

    methodology_reference: str
    methodology_version: str
    administrator_id: str | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    calculation_basis: str | None = None
    document_reference: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "methodology_reference", _text(self.methodology_reference, "methodology_reference"))
        object.__setattr__(self, "methodology_version", _text(self.methodology_version, "methodology_version"))
        object.__setattr__(self, "administrator_id", _opt_text(self.administrator_id, "administrator_id"))
        if self.effective_from is not None and type(self.effective_from) is not date:
            raise TypeError("effective_from must be a civil date or None")
        if self.effective_to is not None and type(self.effective_to) is not date:
            raise TypeError("effective_to must be a civil date or None")
        if self.effective_from is not None and self.effective_to is not None and self.effective_to < self.effective_from:
            raise ValueError("effective_to cannot precede effective_from")
        object.__setattr__(self, "calculation_basis", _opt_text(self.calculation_basis, "calculation_basis"))
        object.__setattr__(self, "document_reference", _opt_text(self.document_reference, "document_reference"))
        object.__setattr__(self, "metadata", _freeze_meta(self.metadata))
