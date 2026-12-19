"""Path-statistic and accumulated-quantity payoffs (extrema, rolling windows, cumulative volume) (Section 16)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..cliquet.base import clip_return
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import (
    RoundingConfig,
    _extract_mode,
    _normalize_ccy,
    apply_rounding,
    resolve_linear_input,
    validate_contract_multiplier,
)
from ..primitives.types import _exact_decimal
from ..spread.base import SpreadPayoffMode
from ..types import PayoffDependency, PayoffResult
from ..vanilla.base import OptionPositionSide
from ..vanilla.intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit
from .base import PathStatisticKind, compute_path_statistic, extract_numeric_path

__all__ = (
    "PathStatisticPayoff",
    "AccumulatedQuantityPayoff",
)


@dataclass(frozen=True, kw_only=True)
class PathStatisticPayoff(NonLinearPayoff):
    """Payoff driven by extrema, rolling statistics, drawdown, or runup over an observation path."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.SCALAR,
        }
    )

    path_key: str
    statistic: PathStatisticKind
    currency: str
    window_size: int | None = None
    expected_length: int | None = None
    mode: SpreadPayoffMode = SpreadPayoffMode.CALL
    strike: Decimal = Decimal("0")
    quantity: Decimal | None = Decimal("1")
    quantity_reference: str | None = None
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "path_key", _text(self.path_key, "path_key"))
        st = self.statistic if isinstance(self.statistic, PathStatisticKind) else PathStatisticKind(str(self.statistic))
        object.__setattr__(self, "statistic", st)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        if st in (
            PathStatisticKind.ROLLING_MAX,
            PathStatisticKind.ROLLING_MIN,
            PathStatisticKind.ROLLING_MEAN,
            PathStatisticKind.ROLLING_SUM,
        ):
            if self.window_size is None or isinstance(self.window_size, bool) or not isinstance(self.window_size, int) or self.window_size < 1:
                raise ValueError(f"{st.value} requires positive integer window_size")
        if self.expected_length is not None:
            if isinstance(self.expected_length, bool) or not isinstance(self.expected_length, int) or self.expected_length < 1:
                raise ValueError("expected_length must be a positive int")
        m = self.mode if isinstance(self.mode, SpreadPayoffMode) else SpreadPayoffMode(str(self.mode))
        object.__setattr__(self, "mode", m)
        object.__setattr__(self, "strike", _exact_decimal(self.strike, "strike"))
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError("quantity must be >= 0")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("PathStatisticPayoff requires quantity or quantity_reference")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.path_key,)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:path",
                dependency_kind="observation_path",
                target_reference=self.path_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        pe = extract_numeric_path(context, self.path_key, expected_length=self.expected_length)
        q_val, ok_q = resolve_linear_input(context, self.quantity_reference, static_value=self.quantity)

        if not pe.is_complete or not ok_q or q_val is None:
            missing: list[str] = []
            if not pe.is_complete:
                missing.append(self.path_key)
            if not ok_q or q_val is None:
                missing.append(self.quantity_reference or "quantity")
            diags: list[str] = [f"observed_points={len(pe.values)}"]
            if self.expected_length is not None:
                diags.append(f"expected_length={self.expected_length}")
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if pe.is_partial else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
                diagnostics=tuple(diags),
            )

        stat_val = compute_path_statistic(pe.values, self.statistic, window_size=self.window_size)
        if self.mode is SpreadPayoffMode.LINEAR:
            per_unit = stat_val - self.strike
        elif self.mode is SpreadPayoffMode.CALL:
            per_unit = call_intrinsic_per_unit(stat_val, self.strike)
        else:
            per_unit = put_intrinsic_per_unit(stat_val, self.strike)

        total_qty = q_val * self.contract_multiplier
        signed = apply_rounding(
            per_unit * total_qty * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=total_qty,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"statistic={self.statistic.value}",
                f"statistic_value={format(stat_val.normalize(), 'f')}",
                f"observed_points={len(pe.values)}",
            ),
        )


@dataclass(frozen=True, kw_only=True)
class AccumulatedQuantityPayoff(NonLinearPayoff):
    """Accumulates observed quantities along a delivery/production path and applies strike/cap/floor and unit rate."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.QUANTITY,
            PayoffCapability.SCALAR,
        }
    )

    quantity_path_key: str
    quantity_unit: str
    rate_per_unit: Decimal
    currency: str
    expected_length: int | None = None
    mode: SpreadPayoffMode = SpreadPayoffMode.CALL
    strike_quantity: Decimal = Decimal("0")
    payout_floor: Decimal | None = None
    payout_cap: Decimal | None = None
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "quantity_path_key", _text(self.quantity_path_key, "quantity_path_key"))
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        object.__setattr__(self, "rate_per_unit", _exact_decimal(self.rate_per_unit, "rate_per_unit"))
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        m = self.mode if isinstance(self.mode, SpreadPayoffMode) else SpreadPayoffMode(str(self.mode))
        object.__setattr__(self, "mode", m)
        object.__setattr__(self, "strike_quantity", _exact_decimal(self.strike_quantity, "strike_quantity"))
        pf = _exact_decimal(self.payout_floor, "payout_floor") if self.payout_floor is not None else None
        pc = _exact_decimal(self.payout_cap, "payout_cap") if self.payout_cap is not None else None
        if pf is not None and pc is not None and pf > pc:
            raise ValueError("payout_floor cannot exceed payout_cap")
        object.__setattr__(self, "payout_floor", pf)
        object.__setattr__(self, "payout_cap", pc)
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)

    def get_underlying_references(self) -> tuple[str, ...]:
        return (self.quantity_path_key,)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        pe = extract_numeric_path(context, self.quantity_path_key, expected_length=self.expected_length)
        if not pe.is_complete:
            acc = sum(pe.values, Decimal("0"))
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if pe.is_partial else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.quantity_path_key,),
                diagnostics=(
                    f"accumulated_so_far={format(acc.normalize(), 'f')}",
                    f"quantity_unit={self.quantity_unit}",
                ),
            )

        total_qty = sum(pe.values, Decimal("0"))
        if self.mode is SpreadPayoffMode.LINEAR:
            excess = total_qty - self.strike_quantity
        elif self.mode is SpreadPayoffMode.CALL:
            excess = call_intrinsic_per_unit(total_qty, self.strike_quantity)
        else:
            excess = put_intrinsic_per_unit(total_qty, self.strike_quantity)

        gross = clip_return(excess * self.rate_per_unit, floor=self.payout_floor, cap=self.payout_cap)
        signed = apply_rounding(gross * self.position_side.sign, self.rounding, unit=self.currency)
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=total_qty,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"accumulated_quantity={format(total_qty.normalize(), 'f')}",
                f"quantity_unit={self.quantity_unit}",
            ),
        )
