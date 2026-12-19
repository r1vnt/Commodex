"""Principal-protected commodity structured note payoff (Section 28.1)."""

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

__all__ = ("PrincipalProtectedPayoff",)

_ZERO = Decimal("0")
_ONE = Decimal("1")


@dataclass(frozen=True, kw_only=True)
class PrincipalProtectedPayoff(BaseStructuredPayoff):
    """Principal-protected note: ``N * (protection_floor + min(cap, participation * max(S_T/S_0 - K_ratio, 0)))``."""

    underlying_key: str
    initial_level: Decimal
    protection_floor: Decimal = _ONE  # e.g. 1.0 = 100% principal protection, 0.90 = 90% partial protection
    participation_rate: Decimal = _ONE
    strike_ratio: Decimal = _ONE
    upside_cap_return: Decimal | None = None  # Optional cap on the commodity return leg

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "underlying_key", _text(self.underlying_key, "underlying_key"))
        il = _exact_decimal(self.initial_level, "initial_level")
        pf = _exact_decimal(self.protection_floor, "protection_floor")
        pr = _exact_decimal(self.participation_rate, "participation_rate")
        sr = _exact_decimal(self.strike_ratio, "strike_ratio")
        if il <= _ZERO:
            raise ValueError("initial_level must be > 0")
        if pf < _ZERO or pr < _ZERO:
            raise ValueError("protection_floor and participation_rate must be >= 0")
        object.__setattr__(self, "initial_level", il)
        object.__setattr__(self, "protection_floor", pf)
        object.__setattr__(self, "participation_rate", pr)
        object.__setattr__(self, "strike_ratio", sr)
        if self.upside_cap_return is not None:
            uc = _exact_decimal(self.upside_cap_return, "upside_cap_return")
            if uc < _ZERO:
                raise ValueError("upside_cap_return must be >= 0")
            object.__setattr__(self, "upside_cap_return", uc)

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

        raw_up = max((spot / self.initial_level) - self.strike_ratio, _ZERO) * self.participation_rate
        if self.upside_cap_return is not None and raw_up > self.upside_cap_return:
            raw_up = self.upside_cap_return
        total = self.notional * (self.protection_floor + raw_up)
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
                f"protection_floor={format(self.protection_floor.normalize(), 'f')}",
                f"commodity_return={format(raw_up.normalize(), 'f')}",
            ),
        )
