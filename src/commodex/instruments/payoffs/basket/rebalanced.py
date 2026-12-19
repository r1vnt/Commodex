"""Periodically rebalanced commodity basket payoff (Section 14.1)."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from types import MappingProxyType
from typing import Any, ClassVar, Mapping

from ...specifications.identifiers import _text
from ..base import PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..spread.base import SpreadPayoffMode
from ..types import PayoffDependency, PayoffResult
from ..vanilla.intrinsic import call_intrinsic_per_unit, put_intrinsic_per_unit
from .base import (
    BaseBasketPayoff,
    BasketConstituent,
    BasketLevelEvaluation,
)

__all__ = (
    "RebalancePeriodSpec",
    "RebalancedBasketPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RebalancePeriodSpec:
    """Single rebalancing period with explicit constituent weights and optional period price keys."""

    period_id: str
    constituent_weights: Mapping[str, Decimal]
    price_keys: Mapping[str, str] = field(default_factory=dict)
    period_weight: Decimal = Decimal("1")

    def __post_init__(self) -> None:
        object.__setattr__(self, "period_id", _text(self.period_id, "period_id"))
        if not self.constituent_weights:
            raise ValueError("RebalancePeriodSpec requires non-empty constituent_weights")
        cleaned_w = {
            _text(k, "constituent_id"): _exact_decimal(v, f"weight[{k}]")
            for k, v in self.constituent_weights.items()
        }
        object.__setattr__(self, "constituent_weights", MappingProxyType(cleaned_w))
        cleaned_pk = {
            _text(k, "constituent_id"): _text(v, f"price_key[{k}]")
            for k, v in self.price_keys.items()
        }
        object.__setattr__(self, "price_keys", MappingProxyType(cleaned_pk))
        pw = _exact_decimal(self.period_weight, "period_weight")
        if pw <= Decimal("0"):
            raise ValueError("period_weight must be > 0")
        object.__setattr__(self, "period_weight", pw)


@dataclass(frozen=True, kw_only=True)
class RebalancedBasketPayoff(BaseBasketPayoff):
    """Basket whose constituent weights rebalance across explicit scheduled periods."""

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.MULTI_ASSET,
            PayoffCapability.PERIODIC,
            PayoffCapability.PATH_DEPENDENT,
            PayoffCapability.SCALAR,
        }
    )

    constituents: tuple[BasketConstituent, ...]
    rebalance_periods: tuple[RebalancePeriodSpec, ...]
    normalise_period_weights: bool = True

    def __post_init__(self) -> None:
        cs = tuple(self.constituents)
        if not cs:
            raise ValueError("RebalancedBasketPayoff requires at least one constituent")
        for c in cs:
            if not isinstance(c, BasketConstituent):
                raise TypeError("All constituents must be BasketConstituent instances")
        ps = tuple(self.rebalance_periods)
        if not ps:
            raise ValueError("RebalancedBasketPayoff requires at least one RebalancePeriodSpec")
        cid_set = {c.constituent_id for c in cs}
        seen_pids: set[str] = set()
        for p in ps:
            if not isinstance(p, RebalancePeriodSpec):
                raise TypeError("All rebalance_periods must be RebalancePeriodSpec instances")
            if p.period_id in seen_pids:
                raise ValueError(f"Duplicate rebalance period_id: {p.period_id!r}")
            seen_pids.add(p.period_id)
            unknown = set(p.constituent_weights.keys()) - cid_set
            if unknown:
                raise ValueError(f"Period {p.period_id!r} references unknown constituents: {sorted(unknown)}")
        object.__setattr__(self, "constituents", cs)
        object.__setattr__(self, "rebalance_periods", ps)
        super().__post_init__()

    def get_constituents(self) -> tuple[BasketConstituent, ...]:
        return self.constituents

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = list(super().get_dependencies())
        seen = {(d.dependency_kind, d.target_reference) for d in deps}
        for period in self.rebalance_periods:
            for cid, pk in period.price_keys.items():
                if ("observable", pk) not in seen:
                    seen.add(("observable", pk))
                    deps.append(
                        PayoffDependency(
                            dependency_id=f"{self.payoff_id}:{period.period_id}:{cid}:price",
                            dependency_kind="observable",
                            target_reference=pk,
                        )
                    )
        return tuple(deps)

    def _evaluate_periods(
        self, context: Any
    ) -> tuple[list[PayoffResult], list[tuple[str, Decimal]], list[str], Decimal, Decimal]:
        eval_mode = _extract_mode(context)
        by_id = {c.constituent_id: c for c in self.constituents}
        comp_results: list[PayoffResult] = []
        contribs: list[tuple[str, Decimal]] = []
        unresolved: list[str] = []
        weighted_sum = Decimal("0")
        total_pw = Decimal("0")

        for period in self.rebalance_periods:
            p_missing: list[str] = []
            p_level = Decimal("0")
            for cid, w in period.constituent_weights.items():
                base_c = by_id[cid]
                pk = period.price_keys.get(cid, base_c.price_key)
                effective_c = BasketConstituent(
                    constituent_id=cid,
                    price_key=pk,
                    weight=w,
                    normalisation=base_c.normalisation,
                )
                price, weight, miss = self._resolve_constituent_price_and_weight(effective_c, context)
                if miss or price is None or weight is None:
                    p_missing.extend(miss)
                    continue
                p_level += weight * price

            if p_missing:
                dedup_miss = tuple(dict.fromkeys(p_missing))
                unresolved.extend(dedup_miss)
                comp_results.append(
                    PayoffResult(
                        payoff_id=f"{self.payoff_id}:{period.period_id}",
                        status=EvaluationStatus.UNRESOLVED,
                        outcome_type=PayoffOutcomeType.CASH,
                        mode=eval_mode,
                        value=None,
                        currency=self.currency,
                        unresolved_requirements=dedup_miss,
                    )
                )
            else:
                contribs.append((period.period_id, p_level))
                weighted_sum += period.period_weight * p_level
                total_pw += period.period_weight
                comp_results.append(
                    PayoffResult(
                        payoff_id=f"{self.payoff_id}:{period.period_id}",
                        status=EvaluationStatus.COMPLETE,
                        outcome_type=PayoffOutcomeType.CASH,
                        mode=eval_mode,
                        value=p_level,
                        currency=self.currency,
                        unit=self.currency,
                    )
                )
        return comp_results, contribs, unresolved, weighted_sum, total_pw

    def compute_basket_level(self, context: Any) -> BasketLevelEvaluation:
        _, contribs, unresolved, weighted_sum, total_pw = self._evaluate_periods(context)
        if unresolved:
            return BasketLevelEvaluation(
                is_complete=False,
                basket_value=None,
                constituent_contributions=tuple(contribs),
                weight_basis=self.weight_basis,
                currency=self.currency,
                unresolved=tuple(dict.fromkeys(unresolved)),
                is_partial=(len(contribs) > 0),
            )
        level = (weighted_sum / total_pw) if self.normalise_period_weights else weighted_sum
        return BasketLevelEvaluation(
            is_complete=True,
            basket_value=level,
            constituent_contributions=tuple(contribs),
            weight_basis=self.weight_basis,
            currency=self.currency,
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        comp_results, contribs, unresolved, weighted_sum, total_pw = self._evaluate_periods(context)
        q_val, ok_q = resolve_linear_input(context, self.quantity_reference, static_value=self.quantity)
        q_miss = () if (ok_q and q_val is not None) else (self.quantity_reference or "quantity",)

        if unresolved or q_miss:
            unres = tuple(dict.fromkeys((*unresolved, *q_miss)))
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.PARTIAL if contribs else EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=unres,
                component_results=tuple(comp_results),
            )

        assert q_val is not None
        level = (weighted_sum / total_pw) if self.normalise_period_weights else weighted_sum
        total_qty = q_val * self.contract_multiplier
        if self.mode is SpreadPayoffMode.LINEAR:
            per_unit = level - self.strike
        elif self.mode is SpreadPayoffMode.CALL:
            per_unit = call_intrinsic_per_unit(level, self.strike)
        else:
            per_unit = put_intrinsic_per_unit(level, self.strike)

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
            component_results=tuple(comp_results),
            diagnostics=(
                f"rebalance_periods={len(self.rebalance_periods)}",
                f"basket_value={format(level.normalize(), 'f')}",
            ),
        )
