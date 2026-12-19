"""Participating structured payoff scaling eligible upside/downside movements (Section 28.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseStructuredPayoff, resolve_structured_value

__all__ = ("ParticipatingStructuredPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class ParticipatingStructuredPayoff(BaseStructuredPayoff):
    """Scales eligible return/price movements: ``N * (base + p_up * max(perf, 0) - p_down * max(-perf, 0))``."""

    underlying_key: str
    initial_level: Decimal
    strike_ratio: Decimal = Decimal("1")  # K / S_0
    upside_participation: Decimal = Decimal("1")
    downside_participation: Decimal = _ZERO
    base_return: Decimal = _ZERO  # e.g. 1.0 for principal + participation note, or 0 for return leg only
    return_cap: Decimal | None = None
    return_floor: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "underlying_key", _text(self.underlying_key, "underlying_key"))
        il = _exact_decimal(self.initial_level, "initial_level")
        if il <= _ZERO:
            raise ValueError("initial_level must be > 0")
        object.__setattr__(self, "initial_level", il)
        object.__setattr__(self, "strike_ratio", _exact_decimal(self.strike_ratio, "strike_ratio"))
        up = _exact_decimal(self.upside_participation, "upside_participation")
        dn = _exact_decimal(self.downside_participation, "downside_participation")
        if up < _ZERO or dn < _ZERO:
            raise ValueError("participation rates must be >= 0")
        object.__setattr__(self, "upside_participation", up)
        object.__setattr__(self, "downside_participation", dn)
        object.__setattr__(self, "base_return", _exact_decimal(self.base_return, "base_return"))
        rc = _exact_decimal(self.return_cap, "return_cap") if self.return_cap is not None else None
        rf = _exact_decimal(self.return_floor, "return_floor") if self.return_floor is not None else None
        if rc is not None and rf is not None and rf > rc:
            raise ValueError("return_floor cannot exceed return_cap")
        object.__setattr__(self, "return_cap", rc)
        object.__setattr__(self, "return_floor", rf)

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.underlying_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:underlying",
                dependency_kind="observable",
                target_reference=self.underlying_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        spot, ok = resolve_structured_value(context, self.underlying_key)
        if not ok or spot is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.underlying_key,),
            )

        perf = (spot / self.initial_level) - self.strike_ratio
        scaled = self.upside_participation * max(perf, _ZERO) - self.downside_participation * max(-perf, _ZERO)
        if self.return_cap is not None and scaled > self.return_cap:
            scaled = self.return_cap
        if self.return_floor is not None and scaled < self.return_floor:
            scaled = self.return_floor
        total = self.notional * (self.base_return + scaled)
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
            diagnostics=(
                f"raw_perf={format(perf.normalize(), 'f')}",
                f"scaled_return={format(scaled.normalize(), 'f')}",
            ),
        )
