"""Structural validation for externally supplied regulatory metadata sockets.

Validation verifies data integrity only and never makes legal compliance determinations.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ....core.conventions.types import EffectivePeriod
from .classification import RegulatoryClassification
from .clearing_eligibility import ClearingEligibilitySpecification
from .environmental_eligibility import EnvironmentalSchemeSpecification
from .jurisdiction import ExemptionReference, JurisdictionReference
from .position_limits import RegulatoryPositionLimitSpecification
from .reporting import ReportingEligibilitySpecification
from .trading_eligibility import TradingEligibilitySpecification

if TYPE_CHECKING:
    from .types import RegulatorySpecification

__all__ = [
    "validate_regulatory_specification",
]


def validate_regulatory_specification(spec: RegulatorySpecification) -> None:
    """Validate structural types and non-duplication on a :class:`RegulatorySpecification`."""
    if spec.effective_period is not None and not isinstance(spec.effective_period, EffectivePeriod):
        raise TypeError("effective_period must be an EffectivePeriod")

    for items, kind, name in (
        (spec.jurisdictions, JurisdictionReference, "jurisdictions"),
        (spec.classifications, RegulatoryClassification, "classifications"),
        (spec.reporting, ReportingEligibilitySpecification, "reporting"),
        (spec.clearing_eligibility, ClearingEligibilitySpecification, "clearing_eligibility"),
        (spec.position_limits, RegulatoryPositionLimitSpecification, "position_limits"),
        (spec.environmental_schemes, EnvironmentalSchemeSpecification, "environmental_schemes"),
        (spec.exemptions, ExemptionReference, "exemptions"),
    ):
        if any(not isinstance(item, kind) for item in items):
            raise TypeError(f"{name} must contain {kind.__name__} instances")

    if spec.trading_eligibility is not None and not isinstance(
        spec.trading_eligibility, TradingEligibilitySpecification
    ):
        raise TypeError("trading_eligibility must be a TradingEligibilitySpecification")

    # Reject duplicate (scheme_id, jurisdiction_code, version) classification entries
    seen_cls: set[tuple[str, str | None, str | None]] = set()
    for c in spec.classifications:
        key = (c.scheme_id, c.jurisdiction_code, c.version)
        if key in seen_cls:
            raise ValueError(f"Duplicate regulatory classification entry for {key!r}")
        seen_cls.add(key)

    # Reject duplicate exemption IDs within the top-level exemptions tuple
    ex_ids = [e.exemption_id for e in spec.exemptions]
    if len(set(ex_ids)) != len(ex_ids):
        raise ValueError("Top-level exemptions cannot contain duplicate exemption_id values")
