"""Deterministic borrowing-base availability and mandatory prepayment payoff (Section 26.2).

Computes contractual advance-rate collateral value and mandatory borrowing-base deficiency
without performing collateral optimisation or credit-risk modelling.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseFinancingPayoff

__all__ = (
    "BorrowingBaseAssetLine",
    "BorrowingBasePayoff",
)

_ZERO = Decimal("0")


@dataclass(frozen=True, slots=True, kw_only=True)
class BorrowingBaseAssetLine:
    """Single eligible collateral category in a commodity borrowing-base facility (e.g. hedged inventory, receivables)."""

    line_id: str
    value_key: str
    advance_rate: Decimal  # Fraction in [0, 1] (equivalent to 1 - haircut)
    line_cap: Decimal | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "line_id", _text(self.line_id, "line_id"))
        object.__setattr__(self, "value_key", _text(self.value_key, "value_key"))
        ar = _exact_decimal(self.advance_rate, "advance_rate")
        if ar < _ZERO or ar > Decimal("1"):
            raise ValueError("advance_rate must lie in [0, 1]")
        object.__setattr__(self, "advance_rate", ar)
        if self.line_cap is not None:
            lc = _exact_decimal(self.line_cap, "line_cap")
            if lc < _ZERO:
                raise ValueError("line_cap must be >= 0")
            object.__setattr__(self, "line_cap", lc)


@dataclass(frozen=True, kw_only=True)
class BorrowingBasePayoff(BaseFinancingPayoff):
    """Computes eligible borrowing base ``min(sum_j V_j * advance_rate_j, facility_cap)`` and mandatory deficiency."""

    asset_lines: tuple[BorrowingBaseAssetLine, ...]
    drawn_balance_key: str
    facility_limit_cap: Decimal | None = None
    reserves_deduction: Decimal = _ZERO

    def __post_init__(self) -> None:
        super().__post_init__()
        lines = tuple(self.asset_lines)
        if not lines:
            raise ValueError("BorrowingBasePayoff requires at least one BorrowingBaseAssetLine")
        for ln in lines:
            if not isinstance(ln, BorrowingBaseAssetLine):
                raise TypeError("asset_lines must contain BorrowingBaseAssetLine instances")
        object.__setattr__(self, "asset_lines", lines)
        object.__setattr__(self, "drawn_balance_key", _text(self.drawn_balance_key, "drawn_balance_key"))
        if self.facility_limit_cap is not None:
            flc = _exact_decimal(self.facility_limit_cap, "facility_limit_cap")
            if flc < _ZERO:
                raise ValueError("facility_limit_cap must be >= 0")
            object.__setattr__(self, "facility_limit_cap", flc)
        rd = _exact_decimal(self.reserves_deduction, "reserves_deduction")
        if rd < _ZERO:
            raise ValueError("reserves_deduction must be >= 0")
        object.__setattr__(self, "reserves_deduction", rd)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:drawn_balance",
                dependency_kind="financing_input",
                target_reference=self.drawn_balance_key,
            )
        ]
        for ln in self.asset_lines:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:line:{ln.line_id}",
                    dependency_kind="collateral_valuation",
                    target_reference=ln.value_key,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        drawn, ok_d = resolve_linear_input(context, self.drawn_balance_key)
        missing: list[str] = [] if (ok_d and drawn is not None) else [self.drawn_balance_key]

        gross_bb = _ZERO
        for ln in self.asset_lines:
            val, ok_v = resolve_linear_input(context, ln.value_key)
            if not ok_v or val is None:
                missing.append(ln.value_key)
                continue
            if val < _ZERO:
                raise ValueError(f"Asset line {ln.line_id!r} value cannot be negative (got {val})")
            contrib = val * ln.advance_rate
            if ln.line_cap is not None and contrib > ln.line_cap:
                contrib = ln.line_cap
            gross_bb += contrib

        if missing or drawn is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
            )

        net_bb = max(gross_bb - self.reserves_deduction, _ZERO)
        if self.facility_limit_cap is not None and net_bb > self.facility_limit_cap:
            net_bb = self.facility_limit_cap

        deficiency = max(drawn - net_bb, _ZERO)
        headroom = max(net_bb - drawn, _ZERO)
        signed = apply_rounding(
            deficiency * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=net_bb * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"borrowing_base={format(net_bb.normalize(), 'f')}",
                f"mandatory_prepayment={format(deficiency.normalize(), 'f')}",
                f"available_headroom={format(headroom.normalize(), 'f')}",
            ),
        )
