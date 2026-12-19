"""Three-valued Kleene logic (TRUE / FALSE / UNKNOWN) and condition protocol (Sections 16 & 30.1).

A missing observation, unconfirmed event, or absent state value NEVER establishes that a
condition is FALSE. Instead it yields ``TruthValue.UNKNOWN`` (mapped to
``TriggerStatus.UNCONFIRMED``), ensuring conditional branches never silently fall through to
the false branch.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, Protocol

from ..digital.threshold import TriggerStatus
from ..primitives.types import _exact_decimal

__all__ = (
    "TruthValue",
    "truth_from_trigger",
    "trigger_from_truth",
    "kleene_not",
    "kleene_and",
    "kleene_or",
    "kleene_xor",
    "kleene_implies",
    "resolve_condition_value",
    "resolve_numeric_value",
    "ConditionEvaluation",
    "ConditionProtocol",
)

_STATE_DIRECT_ATTRS = frozenset(
    {
        "step_index",
        "cumulative_quantity",
        "inventory_level",
        "exercise_count",
        "barrier_triggered",
    }
)


class TruthValue(StrEnum):
    """Strict Kleene strong three-valued logic domain."""

    TRUE = "true"
    FALSE = "false"
    UNKNOWN = "unknown"


def truth_from_trigger(status: TriggerStatus) -> TruthValue:
    """Convert :class:`TriggerStatus` to :class:`TruthValue`."""
    if status is TriggerStatus.TRIGGERED:
        return TruthValue.TRUE
    if status is TriggerStatus.NOT_TRIGGERED:
        return TruthValue.FALSE
    return TruthValue.UNKNOWN


def trigger_from_truth(truth: TruthValue) -> TriggerStatus:
    """Convert :class:`TruthValue` to :class:`TriggerStatus`."""
    if truth is TruthValue.TRUE:
        return TriggerStatus.TRIGGERED
    if truth is TruthValue.FALSE:
        return TriggerStatus.NOT_TRIGGERED
    return TriggerStatus.UNCONFIRMED


def kleene_not(value: TruthValue) -> TruthValue:
    """Three-valued Kleene negation: ``NOT UNKNOWN == UNKNOWN``."""
    if value is TruthValue.TRUE:
        return TruthValue.FALSE
    if value is TruthValue.FALSE:
        return TruthValue.TRUE
    return TruthValue.UNKNOWN


def kleene_and(left: TruthValue, right: TruthValue) -> TruthValue:
    """Three-valued Kleene conjunction: ``FALSE AND UNKNOWN == FALSE``; ``TRUE AND UNKNOWN == UNKNOWN``."""
    if left is TruthValue.FALSE or right is TruthValue.FALSE:
        return TruthValue.FALSE
    if left is TruthValue.TRUE and right is TruthValue.TRUE:
        return TruthValue.TRUE
    return TruthValue.UNKNOWN


def kleene_or(left: TruthValue, right: TruthValue) -> TruthValue:
    """Three-valued Kleene disjunction: ``TRUE OR UNKNOWN == TRUE``; ``FALSE OR UNKNOWN == UNKNOWN``."""
    if left is TruthValue.TRUE or right is TruthValue.TRUE:
        return TruthValue.TRUE
    if left is TruthValue.FALSE and right is TruthValue.FALSE:
        return TruthValue.FALSE
    return TruthValue.UNKNOWN


def kleene_xor(left: TruthValue, right: TruthValue) -> TruthValue:
    """Three-valued Kleene exclusive-OR: ``UNKNOWN`` whenever either operand is ``UNKNOWN``."""
    if left is TruthValue.UNKNOWN or right is TruthValue.UNKNOWN:
        return TruthValue.UNKNOWN
    return TruthValue.TRUE if left is not right else TruthValue.FALSE


def kleene_implies(antecedent: TruthValue, consequent: TruthValue) -> TruthValue:
    """Three-valued Kleene implication ``A -> B`` equivalent to ``(NOT A) OR B``."""
    return kleene_or(kleene_not(antecedent), consequent)


def resolve_condition_value(
    context: Any,
    key: str | None,
    *,
    static_value: Any = None,
    prefer_state: bool = False,
) -> tuple[Any, bool]:
    """Resolve an observation, contractual state value, or parameter without coercing missing values.

    Returns ``(value, found)``. If ``found`` is ``False``, callers MUST treat the condition as
    ``TruthValue.UNKNOWN``.
    """
    if static_value is not None:
        return static_value, True
    if key is None:
        return None, False
    if context is None:
        return None, False

    if isinstance(context, Mapping):
        if key in context and context[key] is not None:
            return context[key], True
        return None, False

    def _from_state() -> tuple[Any, bool]:
        state = getattr(context, "contractual_state", None)
        if state is None:
            return None, False
        if hasattr(state, "values") and key in state.values and state.values[key] is not None:
            return state.values[key], True
        if key in _STATE_DIRECT_ATTRS:
            val = getattr(state, key, None)
            if val is not None:
                return val, True
        return None, False

    def _from_obs() -> tuple[Any, bool]:
        if hasattr(context, "get_observation_value"):
            val, ok, _ = context.get_observation_value(key)
            if ok and val is not None:
                return val, True
        return None, False

    def _from_params() -> tuple[Any, bool]:
        params = getattr(context, "contractual_parameters", None)
        if params is not None:
            val = params.get(key)
            if val is not None:
                return val, True
        return None, False

    search_order = (_from_state, _from_obs, _from_params) if prefer_state else (_from_obs, _from_state, _from_params)
    for fn in search_order:
        val, found = fn()
        if found:
            return val, True
    return None, False


def resolve_numeric_value(
    context: Any,
    key: str | None,
    *,
    static_value: Decimal | None = None,
    prefer_state: bool = False,
) -> tuple[Decimal | None, bool]:
    """Resolve an exact ``Decimal`` input for numeric comparisons/piecewise branching."""
    raw, found = resolve_condition_value(
        context,
        key,
        static_value=static_value,
        prefer_state=prefer_state,
    )
    if not found or raw is None:
        return None, False
    if isinstance(raw, bool):
        raise TypeError(f"Expected numeric value for {key!r}, got bool")
    if hasattr(raw, "value") and not isinstance(raw, Decimal):
        raw = raw.value
    return _exact_decimal(raw, key or "value"), True


@dataclass(frozen=True, slots=True, kw_only=True)
class ConditionEvaluation:
    """Three-valued contractual condition outcome (``TRUE`` / ``FALSE`` / ``UNKNOWN``)."""

    status: TriggerStatus | None = None
    truth_value: TruthValue | None = None
    unresolved_keys: tuple[str, ...] = ()
    detail: str = ""

    def __post_init__(self) -> None:
        st = self.status
        tv = self.truth_value
        if st is None and tv is None:
            raise ValueError("ConditionEvaluation requires either status or truth_value")
        if st is not None:
            st = st if isinstance(st, TriggerStatus) else TriggerStatus(str(st))
        if tv is not None:
            tv = tv if isinstance(tv, TruthValue) else TruthValue(str(tv))
        if st is None:
            assert tv is not None
            st = trigger_from_truth(tv)
        elif tv is None:
            tv = truth_from_trigger(st)
        elif truth_from_trigger(st) is not tv:
            raise ValueError(f"Inconsistent status ({st.value}) and truth_value ({tv.value})")
        object.__setattr__(self, "status", st)
        object.__setattr__(self, "truth_value", tv)
        object.__setattr__(self, "unresolved_keys", tuple(dict.fromkeys(str(k) for k in self.unresolved_keys)))

    @property
    def is_true(self) -> bool:
        return self.truth_value is TruthValue.TRUE

    @property
    def is_false(self) -> bool:
        return self.truth_value is TruthValue.FALSE

    @property
    def is_unknown(self) -> bool:
        return self.truth_value is TruthValue.UNKNOWN

    @property
    def is_triggered(self) -> bool:
        return self.status is TriggerStatus.TRIGGERED

    @property
    def is_unconfirmed(self) -> bool:
        return self.status is TriggerStatus.UNCONFIRMED


class ConditionProtocol(Protocol):
    """Protocol implemented by threshold, comparison, event, state, expression, and logical conditions."""

    def get_required_keys(self) -> tuple[str, ...]: ...
    def evaluate_condition(self, context: Any) -> ConditionEvaluation: ...
