"""Benchmark substitution application integrating Core substitution rules (Section 9)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ....core.conventions.benchmarks.substitution import BenchmarkSubstitutionRule
from .types import BenchmarkObservation, BenchmarkSubstitutionRecord

__all__ = (
    "BenchmarkSubstitutionRule",
    "BenchmarkSubstitutionRecord",
    "apply_benchmark_substitution",
)


def apply_benchmark_substitution(
    rule: BenchmarkSubstitutionRule,
    replacement_observation: BenchmarkObservation,
    *,
    reference_date: date | None = None,
) -> BenchmarkSubstitutionRecord:
    """Apply ``rule`` to a replacement benchmark observation and return an audited substitution record."""
    if not isinstance(rule, BenchmarkSubstitutionRule):
        raise TypeError("rule must be a BenchmarkSubstitutionRule")
    if not isinstance(replacement_observation, BenchmarkObservation):
        raise TypeError("replacement_observation must be a BenchmarkObservation")
    if replacement_observation.benchmark_id != rule.replacement_benchmark_id:
        raise ValueError(
            f"Expected observation for replacement benchmark {rule.replacement_benchmark_id!r}, "
            f"got {replacement_observation.benchmark_id!r}"
        )
    ref_date = reference_date if reference_date is not None else replacement_observation.reference_date
    if type(ref_date) is not date:
        raise TypeError("reference_date must be an exact civil date")
    if rule.effective_date is not None and ref_date < rule.effective_date:
        raise ValueError(
            f"Substitution rule is not effective until {rule.effective_date} (requested {ref_date})"
        )

    adjusted: Decimal = rule.adjusted_replacement_price(replacement_observation.value)
    return BenchmarkSubstitutionRecord(
        rule=rule,
        reference_date=ref_date,
        replacement_price=replacement_observation.value,
        adjusted_price=adjusted,
        unit_conversion_required=rule.unit_conversion_required,
        currency_conversion_required=rule.currency_conversion_required,
        requires_counterparty_consent=rule.requires_counterparty_consent,
    )
