"""Use Base's immutable provenance and verification model."""

from ..base.types import InstrumentMetadata
from ..base.metadata import is_effective, is_known_as_of, known_from, validate_provenance

SpotMetadata = InstrumentMetadata

__all__ = [
    "InstrumentMetadata", "SpotMetadata", "validate_provenance", "is_effective", "is_known_as_of", "known_from",
]
