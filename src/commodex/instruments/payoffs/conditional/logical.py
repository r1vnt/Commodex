"""Short-circuiting Kleene three-valued logical combinators (Sections 16 & 30.1)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from .base import (
    ConditionEvaluation,
    ConditionProtocol,
    TruthValue,
    kleene_not,
    kleene_xor,
)

__all__ = (
    "LogicalOperator",
    "LogicalCondition",
    "NotCondition",
)


class LogicalOperator(StrEnum):
    """Three-valued Kleene logical operators."""

    AND = "and"
    OR = "or"
    NOT = "not"
    XOR = "xor"
    IMPLIES = "implies"


@dataclass(frozen=True, slots=True, kw_only=True)
class LogicalCondition:
    """Short-circuiting 3-valued Kleene logical combination across arbitrary conditions.

    Short-circuit guarantees:
    - ``AND`` stops immediately on the first ``FALSE`` operand without evaluating subsequent operands.
    - ``OR`` stops immediately on the first ``TRUE`` operand without evaluating subsequent operands.
    - ``IMPLIES`` (``A -> B``) stops immediately with ``TRUE`` if ``A`` is ``FALSE``.
    - Missing observations yield ``UNKNOWN`` rather than coercing to ``FALSE``.
    """

    operator: LogicalOperator
    operands: tuple[ConditionProtocol, ...]

    def __post_init__(self) -> None:
        op = self.operator if isinstance(self.operator, LogicalOperator) else LogicalOperator(str(self.operator))
        ops = tuple(self.operands)
        if op is LogicalOperator.NOT and len(ops) != 1:
            raise ValueError("LogicalOperator.NOT requires exactly one operand")
        if op in (LogicalOperator.XOR, LogicalOperator.IMPLIES) and len(ops) != 2:
            raise ValueError(f"LogicalOperator.{op.name} requires exactly two operands")
        if op in (LogicalOperator.AND, LogicalOperator.OR) and len(ops) < 2:
            raise ValueError(f"LogicalOperator.{op.name} requires at least two operands")
        object.__setattr__(self, "operator", op)
        object.__setattr__(self, "operands", ops)

    def get_required_keys(self) -> tuple[str, ...]:
        keys: list[str] = []
        for op in self.operands:
            keys.extend(op.get_required_keys())
        return tuple(dict.fromkeys(keys))

    def evaluate_condition(self, context: Any) -> ConditionEvaluation:
        if self.operator is LogicalOperator.NOT:
            e = self.operands[0].evaluate_condition(context)
            tv = kleene_not(e.truth_value)  # type: ignore[arg-type]
            return ConditionEvaluation(
                truth_value=tv,
                unresolved_keys=e.unresolved_keys if tv is TruthValue.UNKNOWN else (),
                detail=f"NOT({e.detail})",
            )

        if self.operator is LogicalOperator.AND:
            unresolved: list[str] = []
            saw_unknown = False
            for op in self.operands:
                e = op.evaluate_condition(context)
                if e.is_false:
                    return ConditionEvaluation(
                        truth_value=TruthValue.FALSE,
                        detail=f"AND short-circuit FALSE ({e.detail})",
                    )
                if e.is_unknown:
                    saw_unknown = True
                    unresolved.extend(e.unresolved_keys)
            if saw_unknown:
                return ConditionEvaluation(
                    truth_value=TruthValue.UNKNOWN,
                    unresolved_keys=tuple(dict.fromkeys(unresolved)),
                    detail="AND=UNKNOWN",
                )
            return ConditionEvaluation(truth_value=TruthValue.TRUE, detail="AND=TRUE")

        if self.operator is LogicalOperator.OR:
            unresolved = []
            saw_unknown = False
            for op in self.operands:
                e = op.evaluate_condition(context)
                if e.is_true:
                    return ConditionEvaluation(
                        truth_value=TruthValue.TRUE,
                        detail=f"OR short-circuit TRUE ({e.detail})",
                    )
                if e.is_unknown:
                    saw_unknown = True
                    unresolved.extend(e.unresolved_keys)
            if saw_unknown:
                return ConditionEvaluation(
                    truth_value=TruthValue.UNKNOWN,
                    unresolved_keys=tuple(dict.fromkeys(unresolved)),
                    detail="OR=UNKNOWN",
                )
            return ConditionEvaluation(truth_value=TruthValue.FALSE, detail="OR=FALSE")

        if self.operator is LogicalOperator.XOR:
            e1 = self.operands[0].evaluate_condition(context)
            e2 = self.operands[1].evaluate_condition(context)
            tv = kleene_xor(e1.truth_value, e2.truth_value)  # type: ignore[arg-type]
            unres = tuple(dict.fromkeys(e1.unresolved_keys + e2.unresolved_keys)) if tv is TruthValue.UNKNOWN else ()
            return ConditionEvaluation(
                truth_value=tv,
                unresolved_keys=unres,
                detail=f"XOR({e1.detail}, {e2.detail})={tv.value}",
            )

        # IMPLIES: A -> B  ===  (NOT A) OR B
        e_ant = self.operands[0].evaluate_condition(context)
        if e_ant.is_false:
            return ConditionEvaluation(
                truth_value=TruthValue.TRUE,
                detail=f"IMPLIES short-circuit TRUE (antecedent FALSE: {e_ant.detail})",
            )
        e_con = self.operands[1].evaluate_condition(context)
        if e_con.is_true:
            return ConditionEvaluation(
                truth_value=TruthValue.TRUE,
                detail=f"IMPLIES TRUE (consequent TRUE: {e_con.detail})",
            )
        if e_ant.is_true and e_con.is_false:
            return ConditionEvaluation(
                truth_value=TruthValue.FALSE,
                detail="IMPLIES FALSE (TRUE -> FALSE)",
            )
        return ConditionEvaluation(
            truth_value=TruthValue.UNKNOWN,
            unresolved_keys=tuple(dict.fromkeys(e_ant.unresolved_keys + e_con.unresolved_keys)),
            detail="IMPLIES=UNKNOWN",
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class NotCondition:
    """Convenience Kleene 3-valued negation wrapper."""

    condition: ConditionProtocol

    def get_required_keys(self) -> tuple[str, ...]:
        return self.condition.get_required_keys()

    def evaluate_condition(self, context: Any) -> ConditionEvaluation:
        return LogicalCondition(operator=LogicalOperator.NOT, operands=(self.condition,)).evaluate_condition(context)
