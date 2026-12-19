"""Shared immutable base for chooser payoffs — contractual selection between alternative payoff rights (Section 16)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, ClassVar

from ...specifications.identifiers import _text
from ..base import BasePayoff, NonLinearPayoff, PayoffCapability
from ..enums import EvaluationMode, EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, _normalize_ccy
from ..types import PayoffDependency, PayoffResult, _req_utc

__all__ = (
    "ChooserSelection",
    "ChooserBranch",
    "ChooserPayoff",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ChooserSelection:
    """Explicit contractual choice designating which alternative payoff branch was selected."""

    decision_id: str
    selected_choice_id: str
    selection_time: datetime
    is_confirmed_realised: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "decision_id", _text(self.decision_id, "decision_id"))
        object.__setattr__(self, "selected_choice_id", _text(self.selected_choice_id, "selected_choice_id"))
        object.__setattr__(self, "selection_time", _req_utc(self.selection_time, "selection_time"))
        if not isinstance(self.is_confirmed_realised, bool):
            raise TypeError("is_confirmed_realised must be a bool")


@dataclass(frozen=True, slots=True, kw_only=True)
class ChooserBranch:
    """Single alternative payoff right available under a chooser contract."""

    choice_id: str
    payoff: BasePayoff
    description: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "choice_id", _text(self.choice_id, "choice_id"))
        if not isinstance(self.payoff, BasePayoff):
            raise TypeError("ChooserBranch payoff must be a BasePayoff instance")
        if self.description is not None:
            object.__setattr__(self, "description", _text(self.description, "description"))


def _extract_chooser_selection(context: Any, key: str) -> ChooserSelection | str | None:
    if context is None:
        return None
    if isinstance(context, Mapping):
        val = context.get(key)
        if isinstance(val, (ChooserSelection, str)):
            return val
        return None
    params = getattr(context, "contractual_parameters", None)
    if params is not None:
        val = params.get(key)
        if isinstance(val, (ChooserSelection, str)):
            return val
    state = getattr(context, "contractual_state", None)
    if state is not None and key in state.values:
        val = state.values[key]
        if isinstance(val, (ChooserSelection, str)):
            return val
    return None


@dataclass(frozen=True, kw_only=True)
class ChooserPayoff(NonLinearPayoff):
    """Contractual chooser selecting one payoff right from two or more alternative ``branches``.

    Never assumes future optimal model-based selection: an unmade choice returns
    ``EvaluationStatus.UNRESOLVED`` unless ``allow_terminal_best_of_selection=True``
    is explicitly stipulated for a terminal choice-at-expiry contract.
    """

    CAPABILITIES: ClassVar[frozenset[PayoffCapability]] = frozenset(
        {
            PayoffCapability.NON_LINEAR,
            PayoffCapability.CONDITIONAL,
            PayoffCapability.COMPOSITE,
        }
    )

    branches: tuple[ChooserBranch, ...]
    currency: str
    selection_key: str = "chooser_selection"
    allow_terminal_best_of_selection: bool = False

    def __post_init__(self) -> None:
        super().__post_init__()
        bs = tuple(self.branches)
        if len(bs) < 2:
            raise ValueError("ChooserPayoff requires at least two ChooserBranch alternatives")
        seen: set[str] = set()
        for b in bs:
            if not isinstance(b, ChooserBranch):
                raise TypeError("All branches must be ChooserBranch instances")
            if b.choice_id in seen:
                raise ValueError(f"Duplicate chooser choice_id: {b.choice_id!r}")
            seen.add(b.choice_id)
        object.__setattr__(self, "branches", bs)
        object.__setattr__(self, "currency", _normalize_ccy(self.currency, "currency"))
        object.__setattr__(self, "selection_key", _text(self.selection_key, "selection_key"))
        if not isinstance(self.allow_terminal_best_of_selection, bool):
            raise TypeError("allow_terminal_best_of_selection must be a bool")

    def get_underlying_references(self) -> tuple[str, ...]:
        refs: list[str] = []
        for b in self.branches:
            refs.extend(b.payoff.get_underlying_references())
        return tuple(dict.fromkeys(refs))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:selection",
                dependency_kind="contractual_election",
                target_reference=self.selection_key,
            )
        ]
        for b in self.branches:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:branch:{b.choice_id}",
                    dependency_kind="payoff",
                    target_reference=b.payoff.payoff_id,
                )
            )
            deps.extend(b.payoff.get_dependencies())
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        by_id = {b.choice_id: b for b in self.branches}
        sel = _extract_chooser_selection(context, self.selection_key)

        if sel is not None:
            if isinstance(sel, ChooserSelection):
                if eval_mode is EvaluationMode.REALISED and not sel.is_confirmed_realised:
                    raise ValueError(
                        f"ChooserSelection {sel.decision_id!r} is not confirmed realised in REALISED mode"
                    )
                choice_id = sel.selected_choice_id
                decision_diag = (f"decision_id={sel.decision_id}",)
            else:
                choice_id = _text(sel, self.selection_key)
                decision_diag = ()

            if choice_id not in by_id:
                raise ValueError(
                    f"Selected choice_id {choice_id!r} is not a valid branch of {self.payoff_id!r} "
                    f"(valid: {sorted(by_id)})"
                )
            branch = by_id[choice_id]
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
                diagnostics=(
                    f"selected_choice={choice_id}",
                    *decision_diag,
                    *res.diagnostics,
                ),
            )

        if self.allow_terminal_best_of_selection:
            branch_results = [(b.choice_id, b.payoff.evaluate(context)) for b in self.branches]
            incomplete = [
                (cid, r)
                for cid, r in branch_results
                if r.status is not EvaluationStatus.COMPLETE or r.value is None
            ]
            if incomplete:
                unres = tuple(
                    dict.fromkeys(
                        req for _, r in incomplete for req in (r.unresolved_requirements or (r.payoff_id,))
                    )
                )
                has_done = len(incomplete) < len(branch_results)
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.PARTIAL if has_done else EvaluationStatus.UNRESOLVED,
                    outcome_type=PayoffOutcomeType.CASH,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=unres,
                    component_results=tuple(r for _, r in branch_results),
                )
            best_cid, best_res = max(branch_results, key=lambda pair: pair[1].value or Decimal("0"))
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=best_res.outcome_type,
                mode=eval_mode,
                value=best_res.value,
                quantity=best_res.quantity,
                currency=best_res.currency or self.currency,
                unit=best_res.unit,
                component_results=tuple(r for _, r in branch_results),
                diagnostics=(
                    f"selected_choice={best_cid}",
                    "selection_basis=terminal_best_of",
                ),
            )

        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.UNRESOLVED,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=None,
            currency=self.currency,
            unresolved_requirements=(self.selection_key,),
            diagnostics=("selection_status=pending",),
        )
