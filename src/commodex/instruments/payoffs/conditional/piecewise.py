"""Piecewise payoffs with explicit boundary inclusivity, non-overlap checks, and outside-region policies (Section 30.1).

Supports domain-partitioned piecewise definitions such as:
    f(x) = a(x)  for x < L
           b(x)  for L <= x < U
           c(x)  for x >= U

as well as general condition-guarded piecewise branches (``ConditionalPiecewisePayoff``).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import BasePayoff, NonLinearPayoff, PayoffCapability
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, _normalize_ccy
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import ConditionProtocol, resolve_numeric_value

__all__ = (
    "OutsideRegionPolicy",
    "PiecewiseInterval",
    "PiecewiseRegion",
    "PiecewisePayoff",
    "ConditionalPiecewiseBranch",
    "ConditionalPiecewisePayoff",
)


class OutsideRegionPolicy(StrEnum):
    """Explicit treatment when an observed value lies outside all covered piecewise regions."""

    ERROR = "error"
    ZERO = "zero"
    DEFAULT_PAYOFF = "default_payoff"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True, slots=True, kw_only=True)
class PiecewiseInterval:
    """Real interval with explicit boundary inclusivity for unambiguous domain partitioning."""

    lower_bound: Decimal | None = None
    upper_bound: Decimal | None = None
    include_lower: bool = True
    include_upper: bool = False

    def __post_init__(self) -> None:
        lo = _exact_decimal(self.lower_bound, "lower_bound") if self.lower_bound is not None else None
        hi = _exact_decimal(self.upper_bound, "upper_bound") if self.upper_bound is not None else None
        if not isinstance(self.include_lower, bool) or not isinstance(self.include_upper, bool):
            raise TypeError("include_lower and include_upper must be bools")
        if lo is not None and hi is not None:
            if lo > hi:
                raise ValueError(f"PiecewiseInterval lower_bound ({lo}) > upper_bound ({hi})")
            if lo == hi and not (self.include_lower and self.include_upper):
                raise ValueError("Singleton PiecewiseInterval requires both include_lower and include_upper True")
        object.__setattr__(self, "lower_bound", lo)
        object.__setattr__(self, "upper_bound", hi)

    def contains(self, x: Decimal) -> bool:
        if self.lower_bound is not None:
            if self.include_lower:
                if x < self.lower_bound:
                    return False
            elif x <= self.lower_bound:
                return False
        if self.upper_bound is not None:
            if self.include_upper:
                if x > self.upper_bound:
                    return False
            elif x >= self.upper_bound:
                return False
        return True

    def overlaps(self, other: PiecewiseInterval) -> bool:
        """Exact mathematical overlap check respecting endpoint inclusivity/exclusivity."""
        # Effective intersection lower bound
        if self.lower_bound is None:
            lo, inc_lo = other.lower_bound, other.include_lower
        elif other.lower_bound is None:
            lo, inc_lo = self.lower_bound, self.include_lower
        elif self.lower_bound > other.lower_bound:
            lo, inc_lo = self.lower_bound, self.include_lower
        elif other.lower_bound > self.lower_bound:
            lo, inc_lo = other.lower_bound, other.include_lower
        else:
            lo, inc_lo = self.lower_bound, (self.include_lower and other.include_lower)

        # Effective intersection upper bound
        if self.upper_bound is None:
            hi, inc_hi = other.upper_bound, other.include_upper
        elif other.upper_bound is None:
            hi, inc_hi = self.upper_bound, self.include_upper
        elif self.upper_bound < other.upper_bound:
            hi, inc_hi = self.upper_bound, self.include_upper
        elif other.upper_bound < self.upper_bound:
            hi, inc_hi = other.upper_bound, other.include_upper
        else:
            hi, inc_hi = self.upper_bound, (self.include_upper and other.include_upper)

        if lo is None or hi is None:
            return True
        if lo < hi:
            return True
        if lo == hi:
            return inc_lo and inc_hi
        return False


@dataclass(frozen=True, slots=True, kw_only=True)
class PiecewiseRegion:
    """Single non-overlapping interval branch inside a :class:`PiecewisePayoff`."""

    region_id: str
    interval: PiecewiseInterval
    payoff: BasePayoff | None = None
    fixed_amount: Decimal | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "region_id", _text(self.region_id, "region_id"))
        if not isinstance(self.interval, PiecewiseInterval):
            raise TypeError("interval must be a PiecewiseInterval")
        if self.payoff is None and self.fixed_amount is None:
            raise ValueError(f"PiecewiseRegion {self.region_id!r} requires either payoff or fixed_amount")
        if self.payoff is not None and not isinstance(self.payoff, BasePayoff):
            raise TypeError("PiecewiseRegion.payoff must be a BasePayoff or None")
        if self.fixed_amount is not None:
            object.__setattr__(self, "fixed_amount", _exact_decimal(self.fixed_amount, "fixed_amount"))


@dataclass(frozen=True, kw_only=True)
class PiecewisePayoff(NonLinearPayoff):
    """Domain-partitioned piecewise payoff with exact overlap rejection and outside-region policy.

    Rejects ambiguous overlapping regions at construction time and propagates ``UNRESOLVED``
    whenever ``observable_key`` is missing (never silently falling back to ``default_payoff``).
    """

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.CONDITIONAL,
            PayoffCapability.COMPOSITE,
        }
    )

    observable_key: str
    regions: tuple[PiecewiseRegion, ...]
    currency: str
    outside_policy: OutsideRegionPolicy = OutsideRegionPolicy.ERROR
    default_payoff: BasePayoff | None = None
    default_amount: Decimal | None = None
    prefer_state: bool = False

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "observable_key", _text(self.observable_key, "observable_key"))
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        rs = tuple(self.regions)
        if not rs:
            raise ValueError("PiecewisePayoff requires at least one PiecewiseRegion")
        seen_ids: set[str] = set()
        for r in rs:
            if not isinstance(r, PiecewiseRegion):
                raise TypeError("regions must contain PiecewiseRegion instances")
            if r.region_id in seen_ids:
                raise ValueError(f"Duplicate piecewise region_id {r.region_id!r}")
            seen_ids.add(r.region_id)

        # Reject ambiguous overlapping intervals
        for i in range(len(rs)):
            for j in range(i + 1, len(rs)):
                if rs[i].interval.overlaps(rs[j].interval):
                    raise ValueError(
                        f"Ambiguous overlapping piecewise regions: {rs[i].region_id!r} and {rs[j].region_id!r}"
                    )

        pol = (
            self.outside_policy
            if isinstance(self.outside_policy, OutsideRegionPolicy)
            else OutsideRegionPolicy(str(self.outside_policy))
        )
        if self.default_payoff is not None and not isinstance(self.default_payoff, BasePayoff):
            raise TypeError("default_payoff must be a BasePayoff or None")
        if self.default_amount is not None:
            object.__setattr__(self, "default_amount", _exact_decimal(self.default_amount, "default_amount"))
        if pol is OutsideRegionPolicy.DEFAULT_PAYOFF and self.default_payoff is None and self.default_amount is None:
            raise ValueError("OutsideRegionPolicy.DEFAULT_PAYOFF requires default_payoff or default_amount")

        object.__setattr__(self, "regions", rs)
        object.__setattr__(self, "outside_policy", pol)

    def get_underlying_references(self) -> tuple[str, ...]:
        refs = [self.observable_key]
        for r in self.regions:
            if r.payoff is not None:
                refs.extend(r.payoff.get_underlying_references())
        if self.default_payoff is not None:
            refs.extend(self.default_payoff.get_underlying_references())
        return tuple(dict.fromkeys(refs))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:selector:{self.observable_key}",
                dependency_kind="condition_input",
                target_reference=self.observable_key,
            )
        ]
        for r in self.regions:
            if r.payoff is not None:
                deps.extend(r.payoff.get_dependencies())
        if self.default_payoff is not None:
            deps.extend(self.default_payoff.get_dependencies())
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        x, found = resolve_numeric_value(context, self.observable_key, prefer_state=self.prefer_state)
        if not found or x is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.observable_key,),
                diagnostics=("truth_value=unknown", f"missing_selector={self.observable_key}"),
            )

        for region in self.regions:
            if region.interval.contains(x):
                if region.payoff is not None:
                    res = region.payoff.evaluate(context)
                    return PayoffResult(
                        payoff_id=self.payoff_id,
                        status=res.status,
                        outcome_type=res.outcome_type,
                        mode=eval_mode,
                        value=res.value,
                        quantity=res.quantity,
                        currency=res.currency or self.currency,
                        unit=res.unit,
                        unresolved_requirements=res.unresolved_requirements,
                        component_results=(res,),
                        diagnostics=(f"matched_region={region.region_id}", f"{self.observable_key}={x}"),
                    )
                assert region.fixed_amount is not None
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.COMPLETE,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=region.fixed_amount,
                    currency=self.currency,
                    unit=self.currency,
                    diagnostics=(f"matched_region={region.region_id}", f"{self.observable_key}={x}"),
                )

        # Outside all covered regions
        if self.outside_policy is OutsideRegionPolicy.ERROR:
            raise ValueError(
                f"PiecewisePayoff {self.payoff_id!r}: {self.observable_key}={x} lies outside all covered regions"
            )
        if self.outside_policy is OutsideRegionPolicy.ZERO:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=Decimal("0"),
                currency=self.currency,
                unit=self.currency,
                diagnostics=("outside_region_policy=zero", f"{self.observable_key}={x}"),
            )
        if self.outside_policy is OutsideRegionPolicy.UNRESOLVED:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(f"outside_region:{self.observable_key}={x}",),
                diagnostics=("outside_region_policy=unresolved", f"{self.observable_key}={x}"),
            )

        # DEFAULT_PAYOFF
        if self.default_payoff is not None:
            res = self.default_payoff.evaluate(context)
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=res.status,
                outcome_type=res.outcome_type,
                mode=eval_mode,
                value=res.value,
                quantity=res.quantity,
                currency=res.currency or self.currency,
                unit=res.unit,
                unresolved_requirements=res.unresolved_requirements,
                component_results=(res,),
                diagnostics=("outside_region_policy=default_payoff", f"{self.observable_key}={x}"),
            )
        assert self.default_amount is not None
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=self.default_amount,
            currency=self.currency,
            unit=self.currency,
            diagnostics=("outside_region_policy=default_amount", f"{self.observable_key}={x}"),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ConditionalPiecewiseBranch:
    """Single condition-guarded branch inside a :class:`ConditionalPiecewisePayoff`."""

    branch_id: str
    condition: ConditionProtocol
    payoff: BasePayoff | None = None
    fixed_amount: Decimal | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "branch_id", _text(self.branch_id, "branch_id"))
        if self.payoff is None and self.fixed_amount is None:
            raise ValueError(f"ConditionalPiecewiseBranch {self.branch_id!r} requires payoff or fixed_amount")
        if self.payoff is not None and not isinstance(self.payoff, BasePayoff):
            raise TypeError("ConditionalPiecewiseBranch.payoff must be a BasePayoff or None")
        if self.fixed_amount is not None:
            object.__setattr__(self, "fixed_amount", _exact_decimal(self.fixed_amount, "fixed_amount"))


@dataclass(frozen=True, kw_only=True)
class ConditionalPiecewisePayoff(NonLinearPayoff):
    """Multi-condition piecewise payoff enforcing mutual exclusivity and 3-valued ``UNKNOWN`` propagation.

    Unlike naive ``if/elif`` ladders, if ``require_disjoint=True`` (default), all branch conditions
    are checked for ambiguity:
    - If two branches evaluate to ``TRUE`` simultaneously, raises ``ValueError`` (ambiguous overlap).
    - If any branch is ``UNKNOWN`` (and ``require_disjoint=True``, or before a ``TRUE`` branch in
      ordered short-circuit mode ``require_disjoint=False``), propagates ``EvaluationStatus.UNRESOLVED``
      rather than silently skipping an ``UNKNOWN`` branch to a later or default branch!
    """

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.CONDITIONAL,
            PayoffCapability.COMPOSITE,
        }
    )

    branches: tuple[ConditionalPiecewiseBranch, ...]
    currency: str
    require_disjoint: bool = True
    outside_policy: OutsideRegionPolicy = OutsideRegionPolicy.ERROR
    default_payoff: BasePayoff | None = None
    default_amount: Decimal | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        bs = tuple(self.branches)
        if not bs:
            raise ValueError("ConditionalPiecewisePayoff requires at least one branch")
        seen: set[str] = set()
        for b in bs:
            if not isinstance(b, ConditionalPiecewiseBranch):
                raise TypeError("branches must contain ConditionalPiecewiseBranch instances")
            if b.branch_id in seen:
                raise ValueError(f"Duplicate branch_id {b.branch_id!r}")
            seen.add(b.branch_id)
        pol = (
            self.outside_policy
            if isinstance(self.outside_policy, OutsideRegionPolicy)
            else OutsideRegionPolicy(str(self.outside_policy))
        )
        if self.default_payoff is not None and not isinstance(self.default_payoff, BasePayoff):
            raise TypeError("default_payoff must be a BasePayoff or None")
        if self.default_amount is not None:
            object.__setattr__(self, "default_amount", _exact_decimal(self.default_amount, "default_amount"))
        if pol is OutsideRegionPolicy.DEFAULT_PAYOFF and self.default_payoff is None and self.default_amount is None:
            raise ValueError("OutsideRegionPolicy.DEFAULT_PAYOFF requires default_payoff or default_amount")
        object.__setattr__(self, "branches", bs)
        object.__setattr__(self, "outside_policy", pol)

    def get_underlying_references(self) -> tuple[str, ...]:
        refs: list[str] = []
        for b in self.branches:
            refs.extend(b.condition.get_required_keys())
            if b.payoff is not None:
                refs.extend(b.payoff.get_underlying_references())
        if self.default_payoff is not None:
            refs.extend(self.default_payoff.get_underlying_references())
        return tuple(dict.fromkeys(refs))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for b in self.branches:
            for k in b.condition.get_required_keys():
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{b.branch_id}:{k}",
                        dependency_kind="condition_input",
                        target_reference=k,
                    )
                )
            if b.payoff is not None:
                deps.extend(b.payoff.get_dependencies())
        if self.default_payoff is not None:
            deps.extend(self.default_payoff.get_dependencies())
        return tuple(deps)

    def _eval_branch(self, branch: ConditionalPiecewiseBranch, context: Any, eval_mode: Any) -> PayoffResult:
        if branch.payoff is not None:
            res = branch.payoff.evaluate(context)
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=res.status,
                outcome_type=res.outcome_type,
                mode=eval_mode,
                value=res.value,
                quantity=res.quantity,
                currency=res.currency or self.currency,
                unit=res.unit,
                unresolved_requirements=res.unresolved_requirements,
                component_results=(res,),
                diagnostics=(f"matched_branch={branch.branch_id}",),
            )
        assert branch.fixed_amount is not None
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=branch.fixed_amount,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(f"matched_branch={branch.branch_id}",),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        if not self.require_disjoint:
            # Ordered short-circuit evaluation: halt immediately on first TRUE or first UNKNOWN
            for b in self.branches:
                ev = b.condition.evaluate_condition(context)
                if ev.is_unknown:
                    return PayoffResult(
                        payoff_id=self.payoff_id,
                        status=EvaluationStatus.UNRESOLVED,
                        outcome_type=PayoffOutcomeType.CASH,
                        mode=eval_mode,
                        value=None,
                        currency=self.currency,
                        unresolved_requirements=ev.unresolved_keys,
                        diagnostics=("truth_value=unknown", f"blocked_at_branch={b.branch_id}"),
                    )
                if ev.is_true:
                    return self._eval_branch(b, context, eval_mode)
        else:
            matched: list[ConditionalPiecewiseBranch] = []
            unresolved: list[str] = []
            for b in self.branches:
                ev = b.condition.evaluate_condition(context)
                if ev.is_true:
                    matched.append(b)
                elif ev.is_unknown:
                    unresolved.extend(ev.unresolved_keys)
            if len(matched) > 1:
                ids = ", ".join(b.branch_id for b in matched)
                raise ValueError(
                    f"Ambiguous overlapping conditions in ConditionalPiecewisePayoff {self.payoff_id!r}: {ids}"
                )
            if unresolved:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.UNRESOLVED,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=tuple(dict.fromkeys(unresolved)),
                    diagnostics=("truth_value=unknown", "disjoint_check_unresolved"),
                )
            if len(matched) == 1:
                return self._eval_branch(matched[0], context, eval_mode)

        # No branch matched
        if self.outside_policy is OutsideRegionPolicy.ERROR:
            raise ValueError(f"ConditionalPiecewisePayoff {self.payoff_id!r}: no branch condition matched")
        if self.outside_policy is OutsideRegionPolicy.ZERO:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=Decimal("0"),
                currency=self.currency,
                unit=self.currency,
                diagnostics=("outside_region_policy=zero",),
            )
        if self.outside_policy is OutsideRegionPolicy.UNRESOLVED:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=("no_branch_matched",),
                diagnostics=("outside_region_policy=unresolved",),
            )
        if self.default_payoff is not None:
            res = self.default_payoff.evaluate(context)
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=res.status,
                outcome_type=res.outcome_type,
                mode=eval_mode,
                value=res.value,
                quantity=res.quantity,
                currency=res.currency or self.currency,
                unit=res.unit,
                unresolved_requirements=res.unresolved_requirements,
                component_results=(res,),
                diagnostics=("outside_region_policy=default_payoff",),
            )
        assert self.default_amount is not None
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=self.default_amount,
            currency=self.currency,
            unit=self.currency,
            diagnostics=("outside_region_policy=default_amount",),
        )
