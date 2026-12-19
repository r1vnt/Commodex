"""Event-path payoff counting confirmed events or verifying ordered event sequences (Section 16)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import RoundingConfig, _extract_mode, _normalize_ccy, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from ..vanilla.base import OptionPositionSide

__all__ = (
    "EventPathRule",
    "EventPathPayoff",
)


class EventPathRule(StrEnum):
    """How a path of discrete contractual events maps to a payoff."""

    COUNT_OCCURRENCES = "count_occurrences"
    AT_LEAST_COUNT = "at_least_count"
    ALL_CONFIRMED = "all_confirmed"


@dataclass(frozen=True, kw_only=True)
class EventPathPayoff(NonLinearPayoff):
    """Evaluates a sequence of discrete contractual events with strict 3-valued pending-event handling."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.CONDITIONAL,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.SCALAR,
        }
    )

    event_keys: tuple[str, ...]
    currency: str
    rule: EventPathRule = EventPathRule.COUNT_OCCURRENCES
    payout_per_event: Decimal = Decimal("1")
    min_count: int = 1
    max_payable_events: int | None = None
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        ks = tuple(_text(k, "event_key") for k in self.event_keys)
        if not ks:
            raise ValueError("EventPathPayoff requires at least one event_key")
        object.__setattr__(self, "event_keys", ks)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        r = self.rule if isinstance(self.rule, EventPathRule) else EventPathRule(str(self.rule))
        object.__setattr__(self, "rule", r)
        ppe = _exact_decimal(self.payout_per_event, "payout_per_event")
        if ppe < Decimal("0"):
            raise ValueError("payout_per_event must be >= 0")
        object.__setattr__(self, "payout_per_event", ppe)
        if isinstance(self.min_count, bool) or not isinstance(self.min_count, int) or self.min_count < 1:
            raise ValueError("min_count must be a positive int")
        if self.max_payable_events is not None:
            if isinstance(self.max_payable_events, bool) or not isinstance(self.max_payable_events, int) or self.max_payable_events < 0:
                raise ValueError("max_payable_events must be a non-negative int")
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)

    def get_underlying_references(self) -> tuple[str, ...]:
        return self.event_keys

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:event:{k}",
                dependency_kind="event",
                target_reference=k,
            )
            for k in self.event_keys
        )

    def _lookup_event(self, context: Any, key: str) -> bool | None:
        raw: Any = None
        if isinstance(context, Mapping):
            raw = context.get(key)
        elif context is not None:
            state = getattr(context, "contractual_state", None)
            if state is not None and key in state.values:
                raw = state.values[key]
            if raw is None:
                params = getattr(context, "contractual_parameters", None)
                if params is not None:
                    raw = params.get(key)
        if raw is None:
            return None
        if not isinstance(raw, bool):
            raise TypeError(f"Event {key!r} must be a bool (got {type(raw).__name__})")
        return raw

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        occurred = 0
        not_occurred = 0
        pending: list[str] = []

        for k in self.event_keys:
            ev = self._lookup_event(context, k)
            if ev is None:
                pending.append(k)
            elif ev:
                occurred += 1
            else:
                not_occurred += 1

        if self.rule is EventPathRule.AT_LEAST_COUNT:
            if occurred >= self.min_count:
                gross = self.payout_per_event
            elif occurred + len(pending) < self.min_count:
                gross = Decimal("0")
            else:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.PARTIAL if (occurred + not_occurred) > 0 else EvaluationStatus.UNRESOLVED,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=tuple(pending),
                    diagnostics=(f"occurred={occurred}", f"pending={len(pending)}"),
                )
        elif self.rule is EventPathRule.ALL_CONFIRMED:
            if not_occurred > 0:
                gross = Decimal("0")
            elif pending:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.PARTIAL if occurred > 0 else EvaluationStatus.UNRESOLVED,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=tuple(pending),
                    diagnostics=(f"occurred={occurred}", f"pending={len(pending)}"),
                )
            else:
                gross = self.payout_per_event
        else:
            # COUNT_OCCURRENCES: if max_payable_events already reached, can short-circuit!
            if self.max_payable_events is not None and occurred >= self.max_payable_events:
                payable = self.max_payable_events
                gross = Decimal(payable) * self.payout_per_event
            elif pending:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.PARTIAL if (occurred + not_occurred) > 0 else EvaluationStatus.UNRESOLVED,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=tuple(pending),
                    diagnostics=(f"occurred={occurred}", f"pending={len(pending)}"),
                )
            else:
                payable = min(occurred, self.max_payable_events) if self.max_payable_events is not None else occurred
                gross = Decimal(payable) * self.payout_per_event

        signed = apply_rounding(gross * self.position_side.sign, self.rounding, unit=self.currency)
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"rule={self.rule.value}", f"occurred={occurred}"),
        )
