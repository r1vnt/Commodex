"""Futures use the shared immutable ``InstrumentMetadata``.

Metadata (provenance, external identifiers such as exchange symbols, tags)
never changes contractual meaning: two futures that differ only in metadata
are economically identical.
"""

from __future__ import annotations

from ..base.types import InstrumentMetadata

FuturesMetadata = InstrumentMetadata

__all__ = ["FuturesMetadata", "InstrumentMetadata"]
