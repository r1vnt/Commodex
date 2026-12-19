"""Partially realised average decomposition strictly separating known vs final contractual average (Section 9.4)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from ...observables.fixings.fixing_series import FixingSeries
from ..primitives.types import _exact_decimal
from .outstanding_component import OutstandingAverageComponent, extract_outstanding_component
from .realised_component import FixingFinalityRecord, RealisedAverageComponent, extract_realised_component

__all__ = (
    "PartialAverageDecomposition",
    "decompose_partial_average",
    "project_partial_average",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PartialAverageDecomposition:
    """Exact decomposition of ``A = (sum_{i in K} w_i S_i + sum_{j in U} w_j S_j) / sum_{i in K U} w_i`` (Section 9.4).

    Preserves all seven required attributes:
    - ``realised_weighted_sum``
    - ``realised_weight``
    - ``outstanding_requirements``
    - ``outstanding_weight``
    - ``expected_aggregate_denominator``
    - ``revision_policy``
    - ``fixing_finality``

    ``final_contractual_average`` is strictly ``None`` whenever any fixing remains unresolved.
    """

    series_id: str
    realised_weighted_sum: Decimal
    realised_weight: Decimal
    outstanding_requirements: tuple[str, ...]
    outstanding_weight: Decimal
    expected_aggregate_denominator: Decimal
    revision_policy: str
    fixing_finality: tuple[FixingFinalityRecord, ...]
    realised: RealisedAverageComponent
    outstanding: OutstandingAverageComponent
    is_complete: bool
    all_final: bool
    final_contractual_average: Decimal | None

    @property
    def known_average_only(self) -> Decimal | None:
        """Informational average of known observations only (NEVER the final contractual average when partial)."""
        return self.realised.known_only_average


def decompose_partial_average(
    series: FixingSeries,
    *,
    revision_policy: str = "latest_available",
    require_all_final: bool = False,
) -> PartialAverageDecomposition:
    """Decompose ``series`` into realised and outstanding components without mistaking partial for final."""
    if not isinstance(series, FixingSeries):
        raise TypeError(f"Expected FixingSeries (got {type(series).__name__})")

    realised = extract_realised_component(series)
    outstanding = extract_outstanding_component(series)
    denominator = series.total_weight

    # Build full per-fixing finality snapshot covering every entry in the series
    all_finality: list[FixingFinalityRecord] = []
    for entry in series.entries:
        rec = entry.accepted_record
        all_finality.append(
            FixingFinalityRecord(
                requirement_id=entry.requirement.requirement_id,
                classification=entry.classification.value,
                record_id=rec.fixing_id if rec is not None else None,
                status=rec.status.value if rec is not None else None,
                revision=rec.revision if rec is not None else None,
                is_final=entry.is_final,
            )
        )

    all_resolved = outstanding.remaining_count == 0 and outstanding.outstanding_weight == Decimal("0")
    all_final = all_resolved and realised.all_accepted_final
    is_complete = all_final if require_all_final else all_resolved

    final_avg: Decimal | None = None
    if is_complete and denominator > Decimal("0"):
        final_avg = realised.realised_weighted_sum / denominator

    return PartialAverageDecomposition(
        series_id=series.series_id,
        realised_weighted_sum=realised.realised_weighted_sum,
        realised_weight=realised.realised_weight,
        outstanding_requirements=outstanding.outstanding_requirements,
        outstanding_weight=outstanding.outstanding_weight,
        expected_aggregate_denominator=denominator,
        revision_policy=revision_policy,
        fixing_finality=tuple(all_finality),
        realised=realised,
        outstanding=outstanding,
        is_complete=is_complete,
        all_final=all_final,
        final_contractual_average=final_avg,
    )


def project_partial_average(
    series: FixingSeries,
    assumed_remaining: Mapping[str, Decimal | int | str] | Decimal | int | str,
) -> Decimal:
    """Scenario projection combining realised weighted sum with explicit assumed values for unresolved fixings."""
    if not isinstance(series, FixingSeries):
        raise TypeError(f"Expected FixingSeries (got {type(series).__name__})")
    if series.total_weight <= Decimal("0"):
        raise ValueError("FixingSeries total_weight must be strictly positive")

    decomp = decompose_partial_average(series)
    proj_sum = decomp.realised_weighted_sum

    for entry in series.entries:
        if entry.is_accepted:
            continue
        req_id = entry.requirement.requirement_id
        if isinstance(assumed_remaining, Mapping):
            if req_id not in assumed_remaining:
                raise KeyError(f"Missing scenario assumption for unresolved fixing {req_id!r}")
            val = _exact_decimal(assumed_remaining[req_id], f"assumed_remaining[{req_id}]")
        else:
            val = _exact_decimal(assumed_remaining, "assumed_remaining")
        proj_sum += entry.requirement.weight * val

    return proj_sum / decomp.expected_aggregate_denominator
