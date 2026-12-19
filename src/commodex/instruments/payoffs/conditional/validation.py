"""Validation utilities for conditional, multi-stage, and piecewise payoffs (Sections 16 & 30.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .conditional_currency import ConditionalCurrencyPayoff
from .conditional_quantity import ConditionalQuantityPayoff
from .conditional_settlement import ConditionalSettlementPayoff
from .if_else import IfElsePayoff
from .multi_stage import MultiStageConditionalPayoff
from .piecewise import (
    ConditionalPiecewisePayoff,
    OutsideRegionPolicy,
    PiecewiseInterval,
    PiecewisePayoff,
)

__all__ = (
    "ConditionalValidationIssue",
    "ConditionalValidationReport",
    "detect_piecewise_coverage_gaps",
    "validate_conditional_payoff",
)

_CONDITIONAL_TYPES = (
    IfElsePayoff,
    MultiStageConditionalPayoff,
    PiecewisePayoff,
    ConditionalPiecewisePayoff,
    ConditionalQuantityPayoff,
    ConditionalCurrencyPayoff,
    ConditionalSettlementPayoff,
)


@dataclass(frozen=True, slots=True)
class ConditionalValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class ConditionalValidationReport:
    payoff_id: str
    issues: tuple[ConditionalValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)


def _interval_sort_key(iv: PiecewiseInterval) -> tuple[int, Decimal, int]:
    if iv.lower_bound is None:
        return (0, Decimal("0"), 0)
    return (1, iv.lower_bound, 0 if iv.include_lower else 1)


def detect_piecewise_coverage_gaps(intervals: tuple[PiecewiseInterval, ...]) -> tuple[str, ...]:
    """Identify uncovered gaps on the real line across a sequence of non-overlapping intervals."""
    if not intervals:
        return ("(-inf, +inf)",)
    ordered = sorted(intervals, key=_interval_sort_key)
    gaps: list[str] = []

    first = ordered[0]
    if first.lower_bound is not None:
        bracket = ")" if first.include_lower else "]"
        gaps.append(f"(-inf, {first.lower_bound}{bracket}")

    for idx in range(len(ordered) - 1):
        cur = ordered[idx]
        nxt = ordered[idx + 1]
        if cur.upper_bound is None:
            # Already covers through +inf
            return tuple(gaps)
        assert nxt.lower_bound is not None
        if nxt.lower_bound > cur.upper_bound:
            l_br = "(" if cur.include_upper else "["
            r_br = ")" if nxt.include_lower else "]"
            gaps.append(f"{l_br}{cur.upper_bound}, {nxt.lower_bound}{r_br}")
        elif nxt.lower_bound == cur.upper_bound and not (cur.include_upper or nxt.include_lower):
            gaps.append(f"{{{cur.upper_bound}}}")

    last = ordered[-1]
    if last.upper_bound is not None:
        bracket = "(" if last.include_upper else "["
        gaps.append(f"{bracket}{last.upper_bound}, +inf)")

    return tuple(gaps)


def validate_conditional_payoff(
    payoff: Any,
    *,
    raise_on_error: bool = False,
    require_full_piecewise_coverage: bool = False,
) -> ConditionalValidationReport:
    """Validate structural integrity, non-overlap, coverage, and nested branches of conditional payoffs."""
    if not isinstance(payoff, _CONDITIONAL_TYPES):
        raise TypeError(
            "payoff must be a ConditionalPayoff, IfElsePayoff, MultiStageConditionalPayoff, "
            "PiecewisePayoff, ConditionalPiecewisePayoff, ConditionalQuantityPayoff, "
            "ConditionalCurrencyPayoff, or ConditionalSettlementPayoff"
        )

    issues: list[ConditionalValidationIssue] = []

    if isinstance(payoff, MultiStageConditionalPayoff) and not payoff.stages:
        issues.append(ConditionalValidationIssue("EMPTY_STAGES", "Multi-stage payoff has no stages"))

    if isinstance(payoff, PiecewisePayoff):
        rs = payoff.regions
        for i in range(len(rs)):
            for j in range(i + 1, len(rs)):
                if rs[i].interval.overlaps(rs[j].interval):
                    issues.append(
                        ConditionalValidationIssue(
                            "OVERLAPPING_REGIONS",
                            f"Regions {rs[i].region_id!r} and {rs[j].region_id!r} overlap",
                        )
                    )
        gaps = detect_piecewise_coverage_gaps(tuple(r.interval for r in rs))
        if gaps:
            sev = "ERROR" if (require_full_piecewise_coverage and payoff.outside_policy is OutsideRegionPolicy.ERROR) else "WARNING"
            issues.append(
                ConditionalValidationIssue(
                    "COVERAGE_GAP",
                    f"Uncovered real-line gaps: {', '.join(gaps)} (outside_policy={payoff.outside_policy.value})",
                    severity=sev,
                )
            )
        for r in rs:
            if isinstance(r.payoff, _CONDITIONAL_TYPES):
                nested = validate_conditional_payoff(r.payoff, require_full_piecewise_coverage=require_full_piecewise_coverage)
                issues.extend(nested.issues)

    if isinstance(payoff, IfElsePayoff):
        for branch in (payoff.if_true_payoff, payoff.if_false_payoff):
            if isinstance(branch, _CONDITIONAL_TYPES):
                nested = validate_conditional_payoff(branch, require_full_piecewise_coverage=require_full_piecewise_coverage)
                issues.extend(nested.issues)

    report = ConditionalValidationReport(payoff_id=payoff.payoff_id, issues=tuple(issues))
    if raise_on_error and not report.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in issues if i.severity == "ERROR")
        raise ValueError(f"Conditional payoff {payoff.payoff_id!r} failed validation: {msgs}")
    return report
