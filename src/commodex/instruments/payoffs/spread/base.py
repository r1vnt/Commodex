"""Shared immutable base abstractions for linear, call, and put commodity spread payoffs (Section 13)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..averaging.base import AveragingMethod, resolve_averaging_source
from ..averaging.discrete import DiscreteAveragingSpec, evaluate_discrete_average
from ..base import BasePayoff, PayoffCapability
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
from ..types import PayoffDependency, PayoffResult
from ..vanilla.base import OptionPositionSide
from ..vanilla.intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit
from .normalisation import LegNormalisationSpec, normalise_leg_price

__all__ = (
    "SpreadPayoffMode",
    "SpreadLegSpec",
    "SpreadEvaluation",
    "BaseSpreadPayoff",
)


class SpreadPayoffMode(StrEnum):
    """How the computed spread ``S`` is transformed into a contractual payoff."""

    LINEAR = "linear"  # Q * (S - K)
    CALL = "call"      # Q * max(S - K, 0)
    PUT = "put"        # Q * max(K - S, 0)


@dataclass(frozen=True, slots=True, kw_only=True)
class SpreadLegSpec:
    """Single leg of a linear/option spread ``S = sum(a_i * P_i)``."""

    leg_id: str
    price_key: str
    coefficient: Decimal = Decimal("1")
    normalisation: LegNormalisationSpec | None = None
    is_average_series: bool = False
    averaging_method: AveragingMethod = AveragingMethod.ARITHMETIC
    role: str = "leg"

    def __post_init__(self) -> None:
        object.__setattr__(self, "leg_id", _text(self.leg_id, "leg_id"))
        object.__setattr__(self, "price_key", _text(self.price_key, "price_key"))
        object.__setattr__(self, "coefficient", _exact_decimal(self.coefficient, "coefficient"))
        if self.normalisation is not None and not isinstance(self.normalisation, LegNormalisationSpec):
            raise TypeError("normalisation must be a LegNormalisationSpec or None")
        am = (
            self.averaging_method
            if isinstance(self.averaging_method, AveragingMethod)
            else AveragingMethod(str(self.averaging_method))
        )
        object.__setattr__(self, "averaging_method", am)
        object.__setattr__(self, "role", _text(self.role, "role"))


@dataclass(frozen=True, slots=True, kw_only=True)
class SpreadEvaluation:
    """Detailed evaluation breakdown of ``S = sum(a_i * P_i) - C``."""

    is_complete: bool
    spread_value: Decimal | None
    leg_contributions: tuple[tuple[str, Decimal], ...]
    additional_cost: Decimal
    currency: str
    unit: str | None = None
    unresolved: tuple[str, ...] = ()
    is_partial: bool = False


@dataclass(frozen=True, kw_only=True)
class BaseSpreadPayoff(BasePayoff):
    """Common immutable base class for all commodity spread payoffs (Section 13)."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {PayoffCapability.MULTI_ASSET, PayoffCapability.SCALAR}
    )

    currency: str
    mode: SpreadPayoffMode = SpreadPayoffMode.LINEAR
    strike: Decimal = Decimal("0")
    quantity: Decimal | None = Decimal("1")
    quantity_reference: str | None = None
    contract_multiplier: Decimal = Decimal("1")
    additional_cost: Decimal = Decimal("0")
    additional_cost_reference: str | None = None
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None
    spread_unit: str | None = None

    def __post_init__(self) -> None:
        m = self.mode if isinstance(self.mode, SpreadPayoffMode) else SpreadPayoffMode(str(self.mode))
        object.__setattr__(self, "mode", m)
        extra_cap = PayoffCapability.LINEAR if m is SpreadPayoffMode.LINEAR else PayoffCapability.NON_LINEAR
        merged = set(self.capabilities) | {extra_cap}
        object.__setattr__(self, "capabilities", frozenset(merged))
        super().__post_init__()

        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        object.__setattr__(self, "strike", _exact_decimal(self.strike, "strike"))
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError(f"quantity must be >= 0 (got {q})")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("Spread payoff requires either quantity or quantity_reference")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        object.__setattr__(self, "additional_cost", _exact_decimal(self.additional_cost, "additional_cost"))
        if self.additional_cost_reference is not None:
            object.__setattr__(
                self, "additional_cost_reference", _text(self.additional_cost_reference, "additional_cost_reference")
            )
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)

    def get_legs(self) -> tuple[SpreadLegSpec, ...]:
        """Return ordered contractual spread legs ``(a_i, P_i)``."""
        raise NotImplementedError

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(leg.price_key for leg in self.get_legs()))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for leg in self.get_legs():
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:{leg.leg_id}",
                    dependency_kind="observable",
                    target_reference=leg.price_key,
                )
            )
            if leg.normalisation is not None and leg.normalisation.fx_reference is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{leg.leg_id}:fx",
                        dependency_kind="fx",
                        target_reference=leg.normalisation.fx_reference,
                    )
                )
        if self.quantity_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:quantity",
                    dependency_kind="observable",
                    target_reference=self.quantity_reference,
                )
            )
        if self.additional_cost_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:cost",
                    dependency_kind="parameter",
                    target_reference=self.additional_cost_reference,
                )
            )
        return tuple(deps)

    def compute_spread(self, context: Any) -> SpreadEvaluation:
        """Evaluate ``S = sum(a_i * P_i) - C`` with per-leg normalisation and contribution breakdown."""
        legs = self.get_legs()
        contributions: list[tuple[str, Decimal]] = []
        unresolved: list[str] = []
        any_partial = False
        spread_acc = Decimal("0")

        for leg in legs:
            if leg.is_average_series:
                src = resolve_averaging_source(context, leg.price_key)
                if src is None:
                    unresolved.append(leg.price_key)
                    continue
                avg_res = evaluate_discrete_average(
                    src,
                    spec=DiscreteAveragingSpec(method=leg.averaging_method, currency=self.currency),
                )
                if not avg_res.is_complete or avg_res.value is None:
                    any_partial = any_partial or avg_res.observation_count > 0
                    unresolved.extend(avg_res.unresolved_ids or (leg.price_key,))
                    continue
                raw_p = avg_res.value
            else:
                raw_p, ok_p = resolve_linear_input(context, leg.price_key)
                if not ok_p or raw_p is None:
                    unresolved.append(leg.price_key)
                    continue

            norm_p, fx_miss = normalise_leg_price(raw_p, leg.normalisation, context)
            if fx_miss or norm_p is None:
                unresolved.extend(fx_miss)
                continue

            contrib = leg.coefficient * norm_p
            contributions.append((leg.leg_id, contrib))
            spread_acc += contrib

        cost_val = self.additional_cost
        if self.additional_cost_reference is not None:
            c_res, ok_c = resolve_linear_input(context, self.additional_cost_reference, is_parameter=True)
            if not ok_c or c_res is None:
                unresolved.append(self.additional_cost_reference)
            else:
                cost_val += c_res

        if unresolved:
            return SpreadEvaluation(
                is_complete=False,
                spread_value=None,
                leg_contributions=tuple(contributions),
                additional_cost=cost_val,
                currency=self.currency,
                unit=self.spread_unit,
                unresolved=tuple(dict.fromkeys(unresolved)),
                is_partial=(any_partial or len(contributions) > 0),
            )

        return SpreadEvaluation(
            is_complete=True,
            spread_value=spread_acc - cost_val,
            leg_contributions=tuple(contributions),
            additional_cost=cost_val,
            currency=self.currency,
            unit=self.spread_unit,
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        sp = self.compute_spread(context)
        q_val, ok_q = resolve_linear_input(context, self.quantity_reference, static_value=self.quantity)
        extra_unres = () if (ok_q and q_val is not None) else (self.quantity_reference or "quantity",)

        if not sp.is_complete or sp.spread_value is None or extra_unres:
            unres = tuple(dict.fromkeys((*sp.unresolved, *extra_unres)))
            status = EvaluationStatus.PARTIAL if sp.is_partial else EvaluationStatus.UNRESOLVED
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=status,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=unres,
            )

        assert q_val is not None
        total_qty = q_val * self.contract_multiplier
        if self.mode is SpreadPayoffMode.LINEAR:
            per_unit = sp.spread_value - self.strike
        elif self.mode is SpreadPayoffMode.CALL:
            per_unit = call_intrinsic_per_unit(sp.spread_value, self.strike)
        else:
            per_unit = put_intrinsic_per_unit(sp.spread_value, self.strike)

        signed = apply_rounding(
            per_unit * total_qty * self.position_side.sign, self.rounding, unit=self.currency
        )
        diag = [
            f"spread_mode={self.mode.value}",
            f"spread_value={format(sp.spread_value.normalize(), 'f')}",
            f"payoff_per_unit={format(per_unit.normalize(), 'f')}",
        ]
        for lid, val in sp.leg_contributions:
            diag.append(f"leg:{lid}={format(val.normalize(), 'f')}")
        if sp.additional_cost != Decimal("0"):
            diag.append(f"additional_cost={format(sp.additional_cost.normalize(), 'f')}")

        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=total_qty,
            currency=self.currency,
            unit=self.currency,
            diagnostics=tuple(diag),
        )
