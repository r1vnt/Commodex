"""Cliquet payoff with resetting returns, local caps/floors, and global caps/floors (Section 16.3)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar, Sequence

from ...specifications.identifiers import _text
from ..base import NonLinearPayoff, PayoffCapability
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
from .base import (
    CliquetPeriodSpec,
    CliquetReturnDefinition,
    clip_return,
    compute_period_return,
)

__all__ = (
    "evaluate_cliquet_series",
    "CliquetPayoff",
)


def evaluate_cliquet_series(
    prices: Sequence[Decimal],
    *,
    notional: Decimal = Decimal("1"),
    local_floor: Decimal | None = None,
    local_cap: Decimal | None = None,
    global_floor: Decimal | None = None,
    global_cap: Decimal | None = None,
    definition: CliquetReturnDefinition = CliquetReturnDefinition.SIMPLE_PERCENTAGE,
    reference_denominator: Decimal | None = None,
) -> Decimal:
    """Evaluate a sequential price series ``[S_0, S_1, ..., S_n]`` under a cliquet structure."""
    ps = [_exact_decimal(p, "price") for p in prices]
    if len(ps) < 2:
        raise ValueError("Cliquet series requires at least 2 prices [S_0, S_1, ...]")
    n = _exact_decimal(notional, "notional")
    if n < Decimal("0"):
        raise ValueError("notional must be >= 0")

    acc = Decimal("0")
    for s0, s1 in zip(ps[:-1], ps[1:]):
        r = compute_period_return(s0, s1, definition=definition, reference_denominator=reference_denominator)
        acc += clip_return(r, floor=local_floor, cap=local_cap)
    return n * clip_return(acc, floor=global_floor, cap=global_cap)


@dataclass(frozen=True, kw_only=True)
class CliquetPayoff(NonLinearPayoff):
    """Locally and globally capped/floored resetting-return cliquet payoff (Section 16.3).

    Computes ``r_i`` under ``return_definition``, clips each period to ``[f_i, c_i]``,
    sums weighted clipped returns ``sum_i w_i * r_tilde_i``, applies global floor ``F``
    and global cap ``C``, and multiplies by ``notional``.
    """

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.PERIODIC,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.SCALAR,
        }
    )

    periods: tuple[CliquetPeriodSpec, ...]
    currency: str
    return_definition: CliquetReturnDefinition = CliquetReturnDefinition.SIMPLE_PERCENTAGE
    reference_denominator: Decimal | None = None
    default_local_floor: Decimal | None = None
    default_local_cap: Decimal | None = None
    global_floor: Decimal | None = None
    global_cap: Decimal | None = None
    notional: Decimal | None = Decimal("1")
    notional_reference: str | None = None
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        ps = tuple(self.periods)
        if not ps:
            raise ValueError("CliquetPayoff requires at least one CliquetPeriodSpec")
        seen: set[str] = set()
        for p in ps:
            if not isinstance(p, CliquetPeriodSpec):
                raise TypeError("All periods must be CliquetPeriodSpec instances")
            if p.period_id in seen:
                raise ValueError(f"Duplicate cliquet period_id: {p.period_id!r}")
            seen.add(p.period_id)
        object.__setattr__(self, "periods", ps)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))

        rd = (
            self.return_definition
            if isinstance(self.return_definition, CliquetReturnDefinition)
            else CliquetReturnDefinition(str(self.return_definition))
        )
        object.__setattr__(self, "return_definition", rd)

        ref_d = (
            _exact_decimal(self.reference_denominator, "reference_denominator")
            if self.reference_denominator is not None
            else None
        )
        if rd is CliquetReturnDefinition.NORMALISED_DIFFERENCE:
            if ref_d is None or ref_d <= Decimal("0"):
                raise ValueError(
                    "NORMALISED_DIFFERENCE cliquet requires positive reference_denominator"
                )
        object.__setattr__(self, "reference_denominator", ref_d)

        dlf = _exact_decimal(self.default_local_floor, "default_local_floor") if self.default_local_floor is not None else None
        dlc = _exact_decimal(self.default_local_cap, "default_local_cap") if self.default_local_cap is not None else None
        if dlf is not None and dlc is not None and dlf > dlc:
            raise ValueError("default_local_floor cannot exceed default_local_cap")
        object.__setattr__(self, "default_local_floor", dlf)
        object.__setattr__(self, "default_local_cap", dlc)

        gf = _exact_decimal(self.global_floor, "global_floor") if self.global_floor is not None else None
        gc = _exact_decimal(self.global_cap, "global_cap") if self.global_cap is not None else None
        if gf is not None and gc is not None and gf > gc:
            raise ValueError(f"global_floor ({gf}) cannot exceed global_cap ({gc})")
        object.__setattr__(self, "global_floor", gf)
        object.__setattr__(self, "global_cap", gc)

        n = _exact_decimal(self.notional, "notional") if self.notional is not None else None
        if n is not None and n < Decimal("0"):
            raise ValueError("notional must be >= 0")
        object.__setattr__(self, "notional", n)
        if self.notional_reference is not None:
            object.__setattr__(self, "notional_reference", _text(self.notional_reference, "notional_reference"))
        if self.notional is None and self.notional_reference is None:
            raise ValueError("CliquetPayoff requires either notional or notional_reference")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        pside = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", pside)

    def get_underlying_references(self) -> tuple[str, ...]:
        keys: list[str] = []
        for p in self.periods:
            keys.append(p.start_price_key)
            keys.append(p.end_price_key)
        return tuple(dict.fromkeys(keys))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        seen: set[str] = set()
        for p in self.periods:
            for k in (p.start_price_key, p.end_price_key):
                if k not in seen:
                    seen.add(k)
                    deps.append(
                        PayoffDependency(
                            dependency_id=f"{self.payoff_id}:obs:{k}",
                            dependency_kind="observable",
                            target_reference=k,
                        )
                    )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        comp_results: list[PayoffResult] = []
        unresolved: list[str] = []
        acc_return = Decimal("0")
        realised_count = 0

        for p in self.periods:
            s0, ok0 = resolve_linear_input(context, p.start_price_key)
            s1, ok1 = resolve_linear_input(context, p.end_price_key)
            p_miss: list[str] = []
            if not ok0 or s0 is None:
                p_miss.append(p.start_price_key)
            if not ok1 or s1 is None:
                p_miss.append(p.end_price_key)

            if p_miss or s0 is None or s1 is None:
                unresolved.extend(p_miss)
                comp_results.append(
                    PayoffResult(
                        payoff_id=f"{self.payoff_id}:{p.period_id}",
                        status=EvaluationStatus.UNRESOLVED,
                        outcome_type=PayoffOutcomeType.CASH,
                        mode=eval_mode,
                        value=None,
                        currency=self.currency,
                        unresolved_requirements=tuple(p_miss),
                    )
                )
                continue

            raw_r = compute_period_return(
                s0,
                s1,
                definition=self.return_definition,
                reference_denominator=self.reference_denominator,
            )
            fl = p.local_floor if p.local_floor is not None else self.default_local_floor
            cp = p.local_cap if p.local_cap is not None else self.default_local_cap
            clipped_r = clip_return(raw_r, floor=fl, cap=cp)
            weighted_r = p.weight * clipped_r
            acc_return += weighted_r
            realised_count += 1
            comp_results.append(
                PayoffResult(
                    payoff_id=f"{self.payoff_id}:{p.period_id}",
                    status=EvaluationStatus.COMPLETE,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=weighted_r,
                    currency=self.currency,
                    diagnostics=(
                        f"raw_return={format(raw_r.normalize(), 'f')}",
                        f"clipped_return={format(clipped_r.normalize(), 'f')}",
                    ),
                )
            )

        n_val, ok_n = resolve_linear_input(context, self.notional_reference, static_value=self.notional, is_parameter=True)
        if not ok_n or n_val is None:
            unresolved.append(self.notional_reference or "notional")

        if unresolved or n_val is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if realised_count > 0 else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(unresolved)),
                component_results=tuple(comp_results),
                diagnostics=(
                    f"realised_periods={realised_count}/{len(self.periods)}",
                    f"accrued_clipped_return={format(acc_return.normalize(), 'f')}",
                ),
            )

        globally_clipped = clip_return(acc_return, floor=self.global_floor, cap=self.global_cap)
        eff_notional = n_val * self.contract_multiplier
        signed = apply_rounding(
            eff_notional * globally_clipped * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=eff_notional,
            currency=self.currency,
            unit=self.currency,
            component_results=tuple(comp_results),
            diagnostics=(
                f"return_definition={self.return_definition.value}",
                f"accumulated_return={format(acc_return.normalize(), 'f')}",
                f"globally_clipped_return={format(globally_clipped.normalize(), 'f')}",
            ),
        )
