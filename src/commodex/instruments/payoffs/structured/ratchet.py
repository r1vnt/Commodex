"""Ratchet / high-water-mark lock-in structured payoff (Section 28)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult, PayoffState
from .base import BaseStructuredPayoff, extract_state_as_of, resolve_structured_value

__all__ = ("RatchetPayoff",)

_ZERO = Decimal("0")
_ONE = Decimal("1")


@dataclass(frozen=True, kw_only=True)
class RatchetPayoff(BaseStructuredPayoff):
    """Locks in achieved milestone returns along observation dates: ``N * (base + max(locked_floor, final_perf))``."""

    observation_keys: tuple[str, ...]
    initial_level: Decimal
    lock_in_steps: tuple[Decimal, ...]  # Ascending relative return milestones (e.g. (0.10, 0.20, 0.30))
    base_return: Decimal = _ONE  # 1.0 = principal + locked return
    participation: Decimal = _ONE
    prior_locked_return: Decimal = _ZERO

    def __post_init__(self) -> None:
        super().__post_init__()
        oks = tuple(_text(k, "observation_key") for k in self.observation_keys)
        if not oks:
            raise ValueError("RatchetPayoff requires at least one observation_key")
        object.__setattr__(self, "observation_keys", oks)
        il = _exact_decimal(self.initial_level, "initial_level")
        if il <= _ZERO:
            raise ValueError("initial_level must be > 0")
        object.__setattr__(self, "initial_level", il)
        steps = tuple(sorted(_exact_decimal(s, "lock_in_step") for s in self.lock_in_steps))
        if not steps:
            raise ValueError("RatchetPayoff requires at least one lock_in_step")
        object.__setattr__(self, "lock_in_steps", steps)
        object.__setattr__(self, "base_return", _exact_decimal(self.base_return, "base_return"))
        object.__setattr__(self, "participation", _exact_decimal(self.participation, "participation"))
        object.__setattr__(self, "prior_locked_return", _exact_decimal(self.prior_locked_return, "prior_locked_return"))

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(self.observation_keys))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return tuple(
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:obs:{k}",
                dependency_kind="observable",
                target_reference=k,
            )
            for k in self.observation_keys
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        locked = self.prior_locked_return
        last_perf: Decimal | None = None
        missing: list[str] = []
        realised = 0

        for k in self.observation_keys:
            spot, ok = resolve_structured_value(context, k)
            if not ok or spot is None:
                missing.append(k)
                continue
            realised += 1
            perf = (spot / self.initial_level) - _ONE
            last_perf = perf
            for step in self.lock_in_steps:
                if perf >= step and step > locked:
                    locked = step

        st = PayoffState(
            state_id=f"{self.payoff_id}:ratchet_state",
            as_of=extract_state_as_of(context),
            values={"locked_return": locked},
        )
        if missing or last_perf is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if realised > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
                resulting_state=st,
            )

        effective_return = max(locked, max(last_perf, _ZERO)) * self.participation
        total = self.notional * (self.base_return + effective_return)
        signed = apply_rounding(
            total * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            currency=self.currency,
            unit=self.currency,
            resulting_state=st,
            diagnostics=(
                f"locked_return={format(locked.normalize(), 'f')}",
                f"final_perf={format(last_perf.normalize(), 'f')}",
            ),
        )
