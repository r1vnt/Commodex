"""Partial fixing decomposition and hypothetical scenario average calculation (Section 30.2).

Decomposes an arithmetic average into known accepted fixings K and outstanding fixings U:
    A = (sum_{i in K} w_i * S_i + sum_{j in U} w_j * S_j) / (sum_{i in K} w_i + sum_{j in U} w_j)

Any scenario combining known fixings with hypothetical remaining values is strictly tagged
``is_hypothetical_scenario=True`` and ``is_final_settlement=False``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from .final import is_final_fixing_available
from .fixing_series import FixingSeries
from .realised import (
    get_known_average,
    get_realised_weight,
    get_realised_weight_total,
    get_realised_weighted_sum,
)
from .remaining import get_remaining_weight, get_remaining_weight_total
from .types import _exact_decimal

__all__ = (
    "PartialFixingScenario",
    "compute_partial_fixing_scenario",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class PartialFixingScenario:
    """Immutable partial-fixing decomposition separating realised fixings from hypothetical remaining values."""

    series_id: str
    expected_count: int
    accepted_count: int
    outstanding_count: int
    realised_weight: Decimal
    remaining_weight: Decimal
    known_average: Decimal | None
    hypothetical_remaining_average: Decimal | None
    scenario_average: Decimal
    realised_weighted_sum: Decimal
    hypothetical_weighted_sum: Decimal
    total_weight: Decimal
    is_hypothetical_scenario: bool
    is_final_settlement: bool


def compute_partial_fixing_scenario(
    series: FixingSeries,
    *,
    hypothetical_remaining_average: Decimal | int | str | None = None,
    hypothetical_by_requirement_id: Mapping[str, Decimal | int | str] | None = None,
) -> PartialFixingScenario:
    """Compute partial-fixing scenario average combining known accepted fixings with explicit hypothetical values."""
    if not isinstance(series, FixingSeries):
        raise TypeError("series must be a FixingSeries")
    total_w = series.total_weight
    if total_w <= _ZERO:
        raise ValueError("Cannot compute partial fixing scenario for an empty fixing series")

    realised_w_total = get_realised_weight_total(series)
    remaining_w_total = get_remaining_weight_total(series)
    realised_w_sum = get_realised_weighted_sum(series)
    known_avg = get_known_average(series)
    outstanding_entries = tuple(e for e in series.entries if not e.is_accepted)
    accepted_count = series.expected_count - len(outstanding_entries)

    if not outstanding_entries:
        # All fixings realised: no hypothetical component required
        assert known_avg is not None
        return PartialFixingScenario(
            series_id=series.series_id,
            expected_count=series.expected_count,
            accepted_count=accepted_count,
            outstanding_count=0,
            realised_weight=Decimal("1"),
            remaining_weight=_ZERO,
            known_average=known_avg,
            hypothetical_remaining_average=None,
            scenario_average=known_avg,
            realised_weighted_sum=realised_w_sum,
            hypothetical_weighted_sum=_ZERO,
            total_weight=total_w,
            is_hypothetical_scenario=False,
            is_final_settlement=is_final_fixing_available(series),
        )

    hyp_w_sum = _ZERO
    if hypothetical_by_requirement_id is not None:
        for entry in outstanding_entries:
            rid = entry.requirement.requirement_id
            if rid not in hypothetical_by_requirement_id:
                raise ValueError(f"Missing hypothetical fixing value for outstanding requirement {rid!r}")
            hyp_val = _exact_decimal(hypothetical_by_requirement_id[rid], f"hypothetical[{rid}]")
            hyp_w_sum += entry.requirement.weight * hyp_val
        hyp_avg = hyp_w_sum / remaining_w_total
    elif hypothetical_remaining_average is not None:
        hyp_avg = _exact_decimal(hypothetical_remaining_average, "hypothetical_remaining_average")
        hyp_w_sum = remaining_w_total * hyp_avg
    else:
        raise ValueError(
            "Provide either hypothetical_remaining_average or hypothetical_by_requirement_id "
            "when outstanding fixings remain"
        )

    scenario_avg = (realised_w_sum + hyp_w_sum) / total_w
    return PartialFixingScenario(
        series_id=series.series_id,
        expected_count=series.expected_count,
        accepted_count=accepted_count,
        outstanding_count=len(outstanding_entries),
        realised_weight=get_realised_weight(series),
        remaining_weight=get_remaining_weight(series),
        known_average=known_avg,
        hypothetical_remaining_average=hyp_avg,
        scenario_average=scenario_avg,
        realised_weighted_sum=realised_w_sum,
        hypothetical_weighted_sum=hyp_w_sum,
        total_weight=total_w,
        is_hypothetical_scenario=True,
        is_final_settlement=False,
    )
