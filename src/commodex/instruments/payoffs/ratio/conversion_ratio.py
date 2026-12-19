"""Industrial and energy conversion ratio payoff (e.g. market heat rate, crush/crack ratios) (Section 15)."""

from __future__ import annotations

from dataclasses import dataclass

from ...specifications.identifiers import _text
from .base import BaseRatioPayoff

__all__ = ("ConversionRatioPayoff",)


@dataclass(frozen=True, kw_only=True)
class ConversionRatioPayoff(BaseRatioPayoff):
    """Conversion ratio between output and input commodity observables (e.g. Power/Gas implied heat rate)."""

    conversion_name: str = "conversion_ratio"

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "conversion_name", _text(self.conversion_name, "conversion_name"))
