"""Permanent benchmark cessation notice tracking and policy evaluation (Section 9)."""

from __future__ import annotations

from datetime import date

from ....core.conventions.benchmarks.cessation import BenchmarkCessationPolicy
from ....core.conventions.benchmarks.enums import CessationAction, CessationTrigger
from ....core.conventions.benchmarks.identifiers import BenchmarkId
from .types import BenchmarkCessationNotice

__all__ = (
    "BenchmarkCessationPolicy",
    "BenchmarkCessationNotice",
    "record_cessation_notice",
    "is_benchmark_discontinued_as_of",
    "evaluate_cessation_response",
)


def record_cessation_notice(
    benchmark_id: BenchmarkId | str,
    *,
    trigger: CessationTrigger | str,
    announcement_date: date,
    effective_cessation_date: date,
    action: CessationAction | str = CessationAction.SUCCESSOR_BENCHMARK,
    successor_benchmark_id: BenchmarkId | str | None = None,
    administrator_notice_ref: str | None = None,
    notes: str = "",
) -> BenchmarkCessationNotice:
    """Create an immutable :class:`BenchmarkCessationNotice`."""
    return BenchmarkCessationNotice(
        benchmark_id=benchmark_id,
        trigger=trigger,
        announcement_date=announcement_date,
        effective_cessation_date=effective_cessation_date,
        action=action,
        successor_benchmark_id=successor_benchmark_id,
        administrator_notice_ref=administrator_notice_ref,
        notes=notes,
    )


def is_benchmark_discontinued_as_of(notice: BenchmarkCessationNotice, *, as_of_date: date) -> bool:
    """Return ``True`` if the cessation notice is effective on or before ``as_of_date``."""
    if not isinstance(notice, BenchmarkCessationNotice):
        raise TypeError("notice must be a BenchmarkCessationNotice")
    if type(as_of_date) is not date:
        raise TypeError("as_of_date must be an exact civil date")
    return as_of_date >= notice.effective_cessation_date


def evaluate_cessation_response(
    notice: BenchmarkCessationNotice,
    policy: BenchmarkCessationPolicy,
) -> tuple[bool, CessationAction, BenchmarkId | None]:
    """Evaluate whether ``notice.trigger`` activates ``policy`` and return ``(triggered, action, successor_id)``."""
    if not isinstance(notice, BenchmarkCessationNotice):
        raise TypeError("notice must be a BenchmarkCessationNotice")
    if not isinstance(policy, BenchmarkCessationPolicy):
        raise TypeError("policy must be a BenchmarkCessationPolicy")
    if notice.trigger not in policy.triggers:
        return (False, policy.action, None)
    successor = policy.successor_benchmark_id or notice.successor_benchmark_id
    return (True, policy.action, successor)
