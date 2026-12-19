"""Benchmark methodology versioning and applicability helpers (Section 9.2)."""

from __future__ import annotations

from datetime import date

from ....core.conventions.benchmarks.identifiers import MethodologyId
from ....core.conventions.types import EffectivePeriod
from .enums import AssessmentDiscoveryBasis, MethodologyType
from .types import BenchmarkMethodology

__all__ = (
    "BenchmarkMethodology",
    "create_methodology",
    "is_methodology_effective",
    "methodology_changed",
)


def create_methodology(
    methodology_id: MethodologyId | str,
    *,
    version: str,
    methodology_type: MethodologyType | str = MethodologyType.MARKET_ON_CLOSE,
    discovery_basis: AssessmentDiscoveryBasis | str = AssessmentDiscoveryBasis.HYBRID,
    administrator: str | None = None,
    effective_period: EffectivePeriod | None = None,
    assessment_window_description: str | None = None,
    minimum_transaction_count: int | None = None,
    survey_panel_min_size: int | None = None,
    formula_reference: str | None = None,
    notes: str = "",
) -> BenchmarkMethodology:
    """Create an immutable versioned :class:`BenchmarkMethodology`."""
    return BenchmarkMethodology(
        methodology_id=methodology_id,
        version=version,
        methodology_type=methodology_type,
        discovery_basis=discovery_basis,
        administrator=administrator,
        effective_period=effective_period,
        assessment_window_description=assessment_window_description,
        minimum_transaction_count=minimum_transaction_count,
        survey_panel_min_size=survey_panel_min_size,
        formula_reference=formula_reference,
        notes=notes,
    )


def is_methodology_effective(methodology: BenchmarkMethodology, as_of_date: date) -> bool:
    """Return ``True`` if ``methodology`` is effective on ``as_of_date``."""
    if not isinstance(methodology, BenchmarkMethodology):
        raise TypeError("methodology must be a BenchmarkMethodology")
    if type(as_of_date) is not date:
        raise TypeError("as_of_date must be an exact civil date")
    ep = methodology.effective_period
    if ep is None:
        return True
    if ep.start is not None and as_of_date < ep.start:
        return False
    if ep.end is not None and as_of_date > ep.end:
        return False
    return True


def methodology_changed(previous: BenchmarkMethodology, current: BenchmarkMethodology) -> bool:
    """Return ``True`` if methodology identity, version, type, or discovery basis changed."""
    if not isinstance(previous, BenchmarkMethodology) or not isinstance(current, BenchmarkMethodology):
        raise TypeError("previous and current must be BenchmarkMethodology instances")
    return (
        previous.methodology_id != current.methodology_id
        or previous.version != current.version
        or previous.methodology_type is not current.methodology_type
        or previous.discovery_basis is not current.discovery_basis
    )
