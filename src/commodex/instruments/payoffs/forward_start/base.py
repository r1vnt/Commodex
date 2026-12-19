"""Shared immutable base for forward-start / deferred-strike commodity options (Section 16.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType, PayoffRight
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

__all__ = (
    "StrikeDeterminationRule",
    "ForwardStartStrikeResolution",
    "ForwardStartOptionPayoff",
)


class StrikeDeterminationRule(StrEnum):
    """Contractual formula determining the deferred strike ``K`` from ``S_{T_0}`` (Section 16.1)."""

    MULTIPLICATIVE = "multiplicative"  # K = alpha * S_{T_0}
    ADDITIVE = "additive"  # K = S_{T_0} + delta
    AFFINE = "affine"  # K = alpha * S_{T_0} + delta


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardStartStrikeResolution:
    """Outcome of resolving the separate strike-determination observation ``S_{T_0}``."""

    is_resolved: bool
    strike_fixing_value: Decimal | None = None
    determined_strike: Decimal | None = None
    unresolved: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class ForwardStartOptionPayoff(NonLinearPayoff):
    """Forward-start commodity option with deferred strike ``K = alpha * S_{T_0} + delta``.

    Preserves the strike-determination observation ``strike_fixing_key`` (``S_{T_0}``) as an
    explicit separate dependency from the final settlement price ``settlement_price_key`` (``S_T``).
    """

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.TERMINAL,
            PayoffCapability.SCALAR,
        }
    )

    strike_fixing_key: str
    settlement_price_key: str
    right: PayoffRight = PayoffRight.CALL
    currency: str
    strike_rule: StrikeDeterminationRule = StrikeDeterminationRule.MULTIPLICATIVE
    strike_multiplier: Decimal = Decimal("1")  # alpha
    strike_spread: Decimal = Decimal("0")  # delta
    strike_floor: Decimal | None = None
    strike_cap: Decimal | None = None
    quantity: Decimal | None = Decimal("1")
    quantity_reference: str | None = None
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    allow_negative_prices: bool = True
    allow_negative_strikes: bool = True
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "strike_fixing_key", _text(self.strike_fixing_key, "strike_fixing_key"))
        object.__setattr__(self, "settlement_price_key", _text(self.settlement_price_key, "settlement_price_key"))
        r = self.right if isinstance(self.right, PayoffRight) else PayoffRight(str(self.right))
        if r not in (PayoffRight.CALL, PayoffRight.PUT):
            raise ValueError(f"ForwardStartOptionPayoff right must be CALL or PUT (got {r!r})")
        object.__setattr__(self, "right", r)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        sr = (
            self.strike_rule
            if isinstance(self.strike_rule, StrikeDeterminationRule)
            else StrikeDeterminationRule(str(self.strike_rule))
        )
        object.__setattr__(self, "strike_rule", sr)

        alpha = _exact_decimal(self.strike_multiplier, "strike_multiplier")
        if alpha <= Decimal("0"):
            raise ValueError(f"strike_multiplier (alpha) must be > 0 (got {alpha})")
        object.__setattr__(self, "strike_multiplier", alpha)
        delta = _exact_decimal(self.strike_spread, "strike_spread")
        object.__setattr__(self, "strike_spread", delta)

        sf = _exact_decimal(self.strike_floor, "strike_floor") if self.strike_floor is not None else None
        sc = _exact_decimal(self.strike_cap, "strike_cap") if self.strike_cap is not None else None
        if sf is not None and sc is not None and sf > sc:
            raise ValueError(f"strike_floor ({sf}) cannot exceed strike_cap ({sc})")
        object.__setattr__(self, "strike_floor", sf)
        object.__setattr__(self, "strike_cap", sc)

        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError("quantity must be >= 0")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("ForwardStartOptionPayoff requires either quantity or quantity_reference")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((self.strike_fixing_key, self.settlement_price_key)))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:strike_fixing",
                dependency_kind="strike_determination_observable",
                target_reference=self.strike_fixing_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:settlement_price",
                dependency_kind="observable",
                target_reference=self.settlement_price_key,
            ),
        ]
        if self.quantity_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:quantity",
                    dependency_kind="observable",
                    target_reference=self.quantity_reference,
                )
            )
        return tuple(deps)

    def resolve_strike(self, context: Any) -> ForwardStartStrikeResolution:
        """Resolve the deferred strike ``K`` from the strike-determination fixing ``S_{T_0}``."""
        s0, ok0 = resolve_linear_input(context, self.strike_fixing_key)
        if not ok0 or s0 is None:
            return ForwardStartStrikeResolution(
                is_resolved=False,
                unresolved=(self.strike_fixing_key,),
            )
        if not self.allow_negative_prices and s0 < Decimal("0"):
            raise ValueError(f"Negative strike fixing {s0} disallowed for {self.strike_fixing_key!r}")

        if self.strike_rule is StrikeDeterminationRule.MULTIPLICATIVE:
            k = self.strike_multiplier * s0
        elif self.strike_rule is StrikeDeterminationRule.ADDITIVE:
            k = s0 + self.strike_spread
        else:
            k = self.strike_multiplier * s0 + self.strike_spread

        if self.strike_floor is not None and k < self.strike_floor:
            k = self.strike_floor
        if self.strike_cap is not None and k > self.strike_cap:
            k = self.strike_cap
        if not self.allow_negative_strikes and k < Decimal("0"):
            raise ValueError(f"Determined negative strike {k} disallowed for {self.payoff_id!r}")

        return ForwardStartStrikeResolution(
            is_resolved=True,
            strike_fixing_value=s0,
            determined_strike=k,
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        sr = self.resolve_strike(context)
        st, ok_t = resolve_linear_input(context, self.settlement_price_key)
        q_val, ok_q = resolve_linear_input(context, self.quantity_reference, static_value=self.quantity)

        missing: list[str] = list(sr.unresolved)
        if not ok_t or st is None:
            missing.append(self.settlement_price_key)
        if not ok_q or q_val is None:
            missing.append(self.quantity_reference or "quantity")

        if missing or not sr.is_resolved or sr.determined_strike is None or st is None or q_val is None:
            is_partial = sr.is_resolved or (ok_t and st is not None)
            diags: tuple[str, ...] = ()
            if sr.is_resolved and sr.determined_strike is not None:
                diags = (
                    f"determined_strike={format(sr.determined_strike.normalize(), 'f')}",
                    f"strike_fixing={format(sr.strike_fixing_value.normalize(), 'f')}" if sr.strike_fixing_value is not None else "",
                )
                diags = tuple(d for d in diags if d)
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if is_partial else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
                diagnostics=diags,
            )

        if not self.allow_negative_prices and st < Decimal("0"):
            raise ValueError(f"Negative settlement price {st} disallowed for {self.settlement_price_key!r}")

        k = sr.determined_strike
        if self.right is PayoffRight.CALL:
            per_unit = call_intrinsic_per_unit(st, k)
        else:
            per_unit = put_intrinsic_per_unit(st, k)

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
                f"determined_strike={format(k.normalize(), 'f')}",
                f"strike_fixing={format(sr.strike_fixing_value.normalize(), 'f')}" if sr.strike_fixing_value is not None else "",
                f"payoff_per_unit={format(per_unit.normalize(), 'f')}",
            ),
        )
