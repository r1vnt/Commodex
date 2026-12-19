"""Discrete range accrual and continuous range occupation payoffs (Section 16.4)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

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
    ContinuousOccupationEvidence,
    RangeMonitoringMode,
    RangeWindowSpec,
    is_in_range,
)

__all__ = (
    "RangeAccrualPayoff",
    "RangeOccupationPayoff",
)


def _extract_occupation_evidence(context: Any, key: str) -> ContinuousOccupationEvidence | None:
    if context is None:
        return None
    if isinstance(context, Mapping):
        val = context.get(key)
        return val if isinstance(val, ContinuousOccupationEvidence) else None
    params = getattr(context, "contractual_parameters", None)
    if params is not None:
        val = params.get(key)
        if isinstance(val, ContinuousOccupationEvidence):
            return val
    state = getattr(context, "contractual_state", None)
    if state is not None and key in state.values:
        val = state.values[key]
        if isinstance(val, ContinuousOccupationEvidence):
            return val
    return None


@dataclass(frozen=True, kw_only=True)
class RangeAccrualPayoff(NonLinearPayoff):
    """Discrete or continuous range accrual payoff ``Pi = sum_i w_i * c_i * 1_{L_i <= S_i <= U_i}`` (Section 16.4).

    Supports varying ranges ``[L_i, U_i]``, independently supplied accrual rates ``c_i``,
    time-weighted occupation, and multiple observation windows.
    In ``CONTINUOUS`` monitoring mode, sparse discrete observations alone NEVER establish
    exact continuous occupation — valid ``ContinuousOccupationEvidence`` with complete
    coverage must be supplied.
    """

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.CONDITIONAL,
            PayoffCapability.PERIODIC,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.SCALAR,
        }
    )

    windows: tuple[RangeWindowSpec, ...]
    currency: str
    monitoring: RangeMonitoringMode = RangeMonitoringMode.DISCRETE
    normalise_time_weights: bool = False
    notional: Decimal | None = Decimal("1")
    notional_reference: str | None = None
    contract_multiplier: Decimal = Decimal("1")
    position_side: OptionPositionSide = OptionPositionSide.HOLDER
    rounding: RoundingConfig | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        ws = tuple(self.windows)
        if not ws:
            raise ValueError("RangeAccrualPayoff requires at least one RangeWindowSpec")
        seen: set[str] = set()
        for w in ws:
            if not isinstance(w, RangeWindowSpec):
                raise TypeError("All windows must be RangeWindowSpec instances")
            if w.window_id in seen:
                raise ValueError(f"Duplicate range window_id: {w.window_id!r}")
            seen.add(w.window_id)
        object.__setattr__(self, "windows", ws)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        mon = self.monitoring if isinstance(self.monitoring, RangeMonitoringMode) else RangeMonitoringMode(str(self.monitoring))
        object.__setattr__(self, "monitoring", mon)
        n = _exact_decimal(self.notional, "notional") if self.notional is not None else None
        if n is not None and n < Decimal("0"):
            raise ValueError("notional must be >= 0")
        object.__setattr__(self, "notional", n)
        if self.notional_reference is not None:
            object.__setattr__(self, "notional_reference", _text(self.notional_reference, "notional_reference"))
        if self.notional is None and self.notional_reference is None:
            raise ValueError("RangeAccrualPayoff requires notional or notional_reference")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        ps = (
            self.position_side
            if isinstance(self.position_side, OptionPositionSide)
            else OptionPositionSide(str(self.position_side))
        )
        object.__setattr__(self, "position_side", ps)

    def get_underlying_references(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(w.observable_key for w in self.windows))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for w in self.windows:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:{w.window_id}:obs",
                    dependency_kind="observable",
                    target_reference=w.observable_key,
                )
            )
            if w.accrual_rate_key is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{w.window_id}:rate",
                        dependency_kind="observable",
                        target_reference=w.accrual_rate_key,
                    )
                )
            if self.monitoring is RangeMonitoringMode.CONTINUOUS:
                ev_key = w.occupation_evidence_key or f"{w.window_id}:occupation"
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{w.window_id}:occupation_evidence",
                        dependency_kind="continuous_occupation_evidence",
                        target_reference=ev_key,
                    )
                )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        comp_results: list[PayoffResult] = []
        unresolved: list[str] = []
        accrued_total = Decimal("0")
        total_weight = sum((w.time_weight for w in self.windows), Decimal("0"))
        realised_count = 0
        extra_diags: list[str] = []

        for w in self.windows:
            rate, ok_r = resolve_linear_input(
                context, w.accrual_rate_key, static_value=w.accrual_rate, is_parameter=True
            )
            if not ok_r or rate is None:
                unresolved.append(w.accrual_rate_key or f"{w.window_id}:accrual_rate")
                comp_results.append(
                    PayoffResult(
                        payoff_id=f"{self.payoff_id}:{w.window_id}",
                        status=EvaluationStatus.UNRESOLVED,
                        outcome_type=PayoffOutcomeType.CASH,
                        mode=eval_mode,
                        value=None,
                        currency=self.currency,
                        unresolved_requirements=(w.accrual_rate_key or f"{w.window_id}:accrual_rate",),
                    )
                )
                continue

            if self.monitoring is RangeMonitoringMode.DISCRETE:
                val, ok_v = resolve_linear_input(context, w.observable_key)
                if not ok_v or val is None:
                    unresolved.append(w.observable_key)
                    comp_results.append(
                        PayoffResult(
                            payoff_id=f"{self.payoff_id}:{w.window_id}",
                            status=EvaluationStatus.UNRESOLVED,
                            outcome_type=PayoffOutcomeType.CASH,
                            mode=eval_mode,
                            value=None,
                            currency=self.currency,
                            unresolved_requirements=(w.observable_key,),
                        )
                    )
                    continue
                qualifies = is_in_range(
                    val,
                    lower_bound=w.lower_bound,
                    upper_bound=w.upper_bound,
                    lower_boundary=w.lower_boundary,
                    upper_boundary=w.upper_boundary,
                )
                fraction = Decimal("1") if qualifies else Decimal("0")
            else:
                # CONTINUOUS mode: sparse discrete observations are NEVER sufficient (Section 16.4)
                ev_key = w.occupation_evidence_key or f"{w.window_id}:occupation"
                ev = _extract_occupation_evidence(context, ev_key)
                if ev is None or not ev.is_complete_coverage:
                    unresolved.append(ev_key)
                    extra_diags.append("continuous_occupation_unestablished_from_sparse_observations")
                    comp_results.append(
                        PayoffResult(
                            payoff_id=f"{self.payoff_id}:{w.window_id}",
                            status=EvaluationStatus.PARTIAL if ev is not None else EvaluationStatus.UNRESOLVED,
                            outcome_type=PayoffOutcomeType.CASH,
                            mode=eval_mode,
                            value=None,
                            currency=self.currency,
                            unresolved_requirements=(ev_key,),
                            diagnostics=("continuous_occupation_unestablished_from_sparse_observations",),
                        )
                    )
                    continue
                fraction = ev.occupation_fraction

            eff_weight = (w.time_weight / total_weight) if self.normalise_time_weights else w.time_weight
            win_accrual = eff_weight * rate * fraction
            accrued_total += win_accrual
            realised_count += 1
            comp_results.append(
                PayoffResult(
                    payoff_id=f"{self.payoff_id}:{w.window_id}",
                    status=EvaluationStatus.COMPLETE,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=win_accrual,
                    currency=self.currency,
                    diagnostics=(f"occupation_fraction={format(fraction.normalize(), 'f')}",),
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
                    f"realised_windows={realised_count}/{len(self.windows)}",
                    f"accrued_so_far={format(accrued_total.normalize(), 'f')}",
                    *tuple(dict.fromkeys(extra_diags)),
                ),
            )

        eff_notional = n_val * self.contract_multiplier
        signed = apply_rounding(
            eff_notional * accrued_total * self.position_side.sign, self.rounding, unit=self.currency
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
                f"monitoring={self.monitoring.value}",
                f"accrued_total={format(accrued_total.normalize(), 'f')}",
            ),
        )


@dataclass(frozen=True, kw_only=True)
class RangeOccupationPayoff(RangeAccrualPayoff):
    """Continuous range occupation payoff requiring valid continuous occupation duration evidence (Section 16.4)."""

    monitoring: RangeMonitoringMode = RangeMonitoringMode.CONTINUOUS
    normalise_time_weights: bool = True

    def __post_init__(self) -> None:
        if self.monitoring is not RangeMonitoringMode.CONTINUOUS:
            raise ValueError("RangeOccupationPayoff requires monitoring=RangeMonitoringMode.CONTINUOUS")
        super().__post_init__()
