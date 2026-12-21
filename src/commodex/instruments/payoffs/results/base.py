"""Canonical structured multi-component ``PayoffResult`` representation (Section 33.2 & 33.4)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ...observables.types import ObservationReference
from ...specifications.identifiers import _text
from ..enums import EvaluationMode, EvaluationStatus
from ..expressions.base import ExpressionNode
from ..types import PayoffReference, PayoffRequirement, PayoffState
from .diagnostics import PayoffDiagnostic
from .types import ConsumedObservationRecord, PayoffComponentResult

__all__ = ("PayoffResult",)


@dataclass(frozen=True, kw_only=True)
class PayoffResult:
    """Rich multi-component payoff evaluation outcome preserving currencies, units, legs, revisions, and state.

    Matches Section 33.2 exact contract:
    - Preserves heterogeneous components (e.g. USD 100,000 + EUR 50,000 + 10,000 MWh delivery) separately
      until explicitly authorised aggregation/conversion is requested.
    - Strictly distinguishes a genuine zero outcome (``is_zero == True``) from an ``UNRESOLVED`` or
      ``PARTIAL`` evaluation (``is_zero == False``).
    - Strictly distinguishes realised outcomes (``EvaluationMode.REALISED``) from scenario/simulated ones.
    """

    payoff_reference: PayoffReference
    evaluation_status: EvaluationStatus
    evaluation_mode: EvaluationMode
    components: tuple[PayoffComponentResult, ...]
    consumed_observations: tuple[ObservationReference | ConsumedObservationRecord, ...] = ()
    outstanding_requirements: tuple[PayoffRequirement, ...] = ()
    state_before: PayoffState | None = None
    state_after: PayoffState | None = None
    diagnostics: tuple[PayoffDiagnostic, ...] = ()
    context_fingerprint: str | None = None
    residual_expression: ExpressionNode | None = None

    @property
    def realised_components(self):
        return self.components if self.evaluation_mode in (EvaluationMode.REALISED, EvaluationMode.PARTIAL) else ()

    def __post_init__(self) -> None:
        if not isinstance(self.payoff_reference, PayoffReference):
            raise TypeError("payoff_reference must be a PayoffReference")
        st = (
            self.evaluation_status
            if isinstance(self.evaluation_status, EvaluationStatus)
            else EvaluationStatus(str(self.evaluation_status))
        )
        mode = (
            self.evaluation_mode
            if isinstance(self.evaluation_mode, EvaluationMode)
            else EvaluationMode(str(self.evaluation_mode))
        )
        comps = tuple(self.components)
        for c in comps:
            if not isinstance(c, PayoffComponentResult):
                raise TypeError("components must contain PayoffComponentResult instances")
        obs = tuple(self.consumed_observations)
        for o in obs:
            if not isinstance(o, (ObservationReference, ConsumedObservationRecord)):
                raise TypeError("consumed_observations must contain ObservationReference or ConsumedObservationRecord")
        reqs = tuple(self.outstanding_requirements)
        for r in reqs:
            if not isinstance(r, PayoffRequirement):
                raise TypeError("outstanding_requirements must contain PayoffRequirement instances")
        if self.state_before is not None and not isinstance(self.state_before, PayoffState):
            raise TypeError("state_before must be a PayoffState or None")
        if self.state_after is not None and not isinstance(self.state_after, PayoffState):
            raise TypeError("state_after must be a PayoffState or None")
        diags = tuple(self.diagnostics)
        for d in diags:
            if not isinstance(d, PayoffDiagnostic):
                raise TypeError("diagnostics must contain PayoffDiagnostic instances")
        if self.context_fingerprint is not None:
            object.__setattr__(self, "context_fingerprint", _text(self.context_fingerprint, "context_fingerprint"))

        object.__setattr__(self, "evaluation_status", st)
        object.__setattr__(self, "evaluation_mode", mode)
        object.__setattr__(self, "components", comps)
        object.__setattr__(self, "consumed_observations", obs)
        object.__setattr__(self, "outstanding_requirements", reqs)
        object.__setattr__(self, "diagnostics", diags)

    @property
    def is_complete(self) -> bool:
        return self.evaluation_status is EvaluationStatus.COMPLETE

    @property
    def is_partial(self) -> bool:
        return self.evaluation_status is EvaluationStatus.PARTIAL

    @property
    def is_unresolved(self) -> bool:
        return self.evaluation_status is EvaluationStatus.UNRESOLVED

    @property
    def is_realised(self) -> bool:
        return self.evaluation_mode is EvaluationMode.REALISED

    @property
    def is_simulated_or_scenario(self) -> bool:
        return self.evaluation_mode in (EvaluationMode.SCENARIO, EvaluationMode.SIMULATED)

    @property
    def is_zero(self) -> bool:
        """True ONLY when evaluation is COMPLETE and every numeric component is zero (never True for UNRESOLVED)."""
        if not self.is_complete:
            return False
        if not self.components:
            return True
        for c in self.components:
            for attr in ("amount", "value", "quantity"):
                v = getattr(c, attr, None)
                if isinstance(v, Decimal) and v != Decimal("0"):
                    return False
        return True

    @property
    def currencies(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(c.currency for c in self.components if c.currency is not None))

    @property
    def units(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(c.unit for c in self.components if c.unit is not None))

    @property
    def leg_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(c.leg_id for c in self.components if c.leg_id is not None))
