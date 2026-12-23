"""Contractual exposure records produced by resolution, grouped by dimension."""

from __future__ import annotations

from dataclasses import dataclass

from ..exposure.common import ForwardExposure, ForwardExposureType
from .diagnostics import ComponentStatus


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardExposureResult:
    """Contractual commitments only; no sensitivities, deltas or market values."""

    status: ComponentStatus
    exposures: tuple[ForwardExposure, ...] = ()

    def of_type(self, exposure_type) -> tuple[ForwardExposure, ...]:
        kind = ForwardExposureType(exposure_type)
        return tuple(e for e in self.exposures if e.exposure_type is kind)


__all__ = ["ForwardExposureResult"]
