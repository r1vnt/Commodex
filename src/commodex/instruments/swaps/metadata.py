"""Swaps use the shared immutable ``InstrumentMetadata``.

Metadata (provenance, confirmation and external identifiers, tags) never
changes contractual meaning: two swaps that differ only in metadata are
economically identical.
"""

from __future__ import annotations

from ..base.types import InstrumentMetadata

SwapMetadata = InstrumentMetadata

__all__ = ["InstrumentMetadata", "SwapMetadata"]
