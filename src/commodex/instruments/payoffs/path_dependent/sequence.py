"""Ordered multi-step sequence and consecutive-streak matching along paths (Section 31.1)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..conditional.comparison import ComparisonOperator, evaluate_comparison_operator
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, _normalize_ccy
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import extract_numeric_path

__all__ = (
    "SequenceStepPredicate",
    "SequenceMatchResult",
    "evaluate_ordered_sequence",
    "SequencePathPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SequenceStepPredicate:
    """Single step predicate in an ordered sequence (e.g. price >= 90 then price <= 70)."""

    step_label: str
    operator: ComparisonOperator
    threshold: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "step_label", _text(self.step_label, "step_label"))
        op = self.operator if isinstance(self.operator, ComparisonOperator) else ComparisonOperator(str(self.operator))
        object.__setattr__(self, "operator", op)
        object.__setattr__(self, "threshold", _exact_decimal(self.threshold, "threshold"))

    def matches(self, x: Decimal) -> bool:
        return evaluate_comparison_operator(x, self.operator, self.threshold)


@dataclass(frozen=True, slots=True, kw_only=True)
class SequenceMatchResult:
    """Outcome of ordered subsequence or consecutive-match scanning along a path."""

    matched: bool
    matched_indices: tuple[int, ...]
    steps_matched: int
    total_steps_required: int


def evaluate_ordered_sequence(
    values: Sequence[Decimal],
    predicates: Sequence[SequenceStepPredicate],
    *,
    contiguous: bool = False,
) -> SequenceMatchResult:
    """Match an ordered tuple of predicates against ``values`` (subsequence or contiguous block)."""
    vs = [_exact_decimal(v, "path_value") for v in values]
    preds = tuple(predicates)
    if not preds:
        raise ValueError("predicates must be non-empty")

    if contiguous:
        m = len(preds)
        for start in range(len(vs) - m + 1):
            if all(preds[k].matches(vs[start + k]) for k in range(m)):
                return SequenceMatchResult(
                    matched=True,
                    matched_indices=tuple(range(start, start + m)),
                    steps_matched=m,
                    total_steps_required=m,
                )
        return SequenceMatchResult(
            matched=False,
            matched_indices=(),
            steps_matched=0,
            total_steps_required=m,
        )

    matched_idx: list[int] = []
    p_idx = 0
    for idx, v in enumerate(vs):
        if preds[p_idx].matches(v):
            matched_idx.append(idx)
            p_idx += 1
            if p_idx == len(preds):
                return SequenceMatchResult(
                    matched=True,
                    matched_indices=tuple(matched_idx),
                    steps_matched=len(preds),
                    total_steps_required=len(preds),
                )
    return SequenceMatchResult(
        matched=False,
        matched_indices=tuple(matched_idx),
        steps_matched=p_idx,
        total_steps_required=len(preds),
    )


@dataclass(frozen=True, kw_only=True)
class SequencePathPayoff(NonLinearPayoff):
    """Pays ``payout_if_matched`` if an ordered (or contiguous) sequence of path conditions occurs."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.NON_LINEAR, PayoffCapability.PATH_DEPENDENT, PayoffCapability.CONDITIONAL}
    )

    path_key: str
    predicates: tuple[SequenceStepPredicate, ...]
    currency: str
    payout_if_matched: Decimal
    payout_if_unmatched: Decimal = Decimal("0")
    contiguous: bool = False
    expected_length: int | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        ps = tuple(self.predicates)
        if not ps:
            raise ValueError("SequencePathPayoff requires at least one SequenceStepPredicate")
        object.__setattr__(self, "predicates", ps)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        object.__setattr__(self, "payout_if_matched", _exact_decimal(self.payout_if_matched, "payout_if_matched"))
        object.__setattr__(self, "payout_if_unmatched", _exact_decimal(self.payout_if_unmatched, "payout_if_unmatched"))

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.path_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:path:{self.path_key}",
                dependency_kind="observation_path",
                target_reference=self.path_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        ext = extract_numeric_path(context, self.path_key, expected_length=self.expected_length)
        if not ext.is_complete:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if ext.is_partial else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.path_key,),
            )

        res = evaluate_ordered_sequence(ext.values, self.predicates, contiguous=self.contiguous)
        val = self.payout_if_matched if res.matched else self.payout_if_unmatched
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=val,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"sequence_matched={res.matched}", f"steps_matched={res.steps_matched}/{res.total_steps_required}"),
        )
