"""Compliance shortfall payoff using externally supplied obligations and penalties (Section 25.1).

Payoffs NEVER infer current regulatory compliance obligations or statutory penalty rates independently;
both the compliance obligation and applicable penalty rate must be externally supplied.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...observables.environmental.compliance import ComplianceObservation
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseEnvironmentalPayoff, EnvironmentalUnitIdentity, resolve_environmental_object

__all__ = ("ComplianceShortfallPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class ComplianceShortfallPayoff(BaseEnvironmentalPayoff):
    """Externally specified compliance deficiency ``max(Q_obligation - Q_surrendered, 0) * R_penalty``."""

    entitlement_identity: EnvironmentalUnitIdentity
    # Externally supplied compliance obligation (via ComplianceObservation OR explicit obligation/surrendered keys)
    compliance_observation_key: str | None = None
    compliance_obligation_key: str | None = None
    surrendered_quantity_key: str | None = None
    # Externally supplied statutory/contractual penalty rate (never hardcoded!)
    penalty_rate: Decimal | None = None
    penalty_rate_key: str | None = None
    make_good_surrender_required: bool = True  # e.g. paying penalty does not extinguish residual surrender duty

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.entitlement_identity, EnvironmentalUnitIdentity):
            raise TypeError("ComplianceShortfallPayoff requires an explicit EnvironmentalUnitIdentity")
        if self.compliance_observation_key is not None:
            object.__setattr__(
                self, "compliance_observation_key", _text(self.compliance_observation_key, "compliance_observation_key")
            )
        if self.compliance_obligation_key is not None:
            object.__setattr__(
                self, "compliance_obligation_key", _text(self.compliance_obligation_key, "compliance_obligation_key")
            )
        if self.surrendered_quantity_key is not None:
            object.__setattr__(
                self, "surrendered_quantity_key", _text(self.surrendered_quantity_key, "surrendered_quantity_key")
            )
        has_obs = self.compliance_observation_key is not None
        has_pair = self.compliance_obligation_key is not None and self.surrendered_quantity_key is not None
        if not (has_obs or has_pair):
            raise ValueError(
                "ComplianceShortfallPayoff requires externally supplied compliance_observation_key OR "
                "both compliance_obligation_key and surrendered_quantity_key"
            )
        if self.penalty_rate is not None:
            pr = _exact_decimal(self.penalty_rate, "penalty_rate")
            if pr < _ZERO:
                raise ValueError("penalty_rate must be >= 0")
            object.__setattr__(self, "penalty_rate", pr)
        if self.penalty_rate_key is not None:
            object.__setattr__(self, "penalty_rate_key", _text(self.penalty_rate_key, "penalty_rate_key"))
        if self.penalty_rate is None and self.penalty_rate_key is None:
            raise ValueError(
                "ComplianceShortfallPayoff requires externally supplied penalty_rate or penalty_rate_key (never hardcoded)"
            )

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for name, key in (
            ("compliance_observation", self.compliance_observation_key),
            ("compliance_obligation", self.compliance_obligation_key),
            ("surrendered_quantity", self.surrendered_quantity_key),
            ("penalty_rate", self.penalty_rate_key),
        ):
            if key is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{name}",
                        dependency_kind="regulatory_external_input",
                        target_reference=key,
                    )
                )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        rate, ok_r = resolve_linear_input(
            context,
            self.penalty_rate_key,
            static_value=None if self.penalty_rate_key is not None else self.penalty_rate,
            is_parameter=True,
        )
        missing: list[str] = [] if (ok_r and rate is not None) else [self.penalty_rate_key or "penalty_rate"]

        q_ob: Decimal | None = None
        q_sur: Decimal | None = None
        if self.compliance_observation_key is not None:
            raw_c, ok_c = resolve_environmental_object(context, self.compliance_observation_key)
            if not ok_c or raw_c is None:
                missing.append(self.compliance_observation_key)
            elif not isinstance(raw_c, ComplianceObservation):
                raise TypeError(f"Expected ComplianceObservation for {self.compliance_observation_key!r}")
            else:
                if raw_c.scheme_reference and raw_c.scheme_reference != self.entitlement_identity.scheme_id:
                    raise ValueError(
                        f"ComplianceObservation scheme {raw_c.scheme_reference!r} != {self.entitlement_identity.scheme_id!r}"
                    )
                q_ob = raw_c.obligated_quantity
                q_sur = raw_c.surrendered_quantity
        else:
            q_ob, ok_o = resolve_linear_input(context, self.compliance_obligation_key)
            q_sur, ok_s = resolve_linear_input(context, self.surrendered_quantity_key)
            if not ok_o or q_ob is None:
                missing.append(self.compliance_obligation_key or "compliance_obligation")
            if not ok_s or q_sur is None:
                missing.append(self.surrendered_quantity_key or "surrendered_quantity")

        if missing or rate is None or q_ob is None or q_sur is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(dict.fromkeys(missing)),
            )

        shortfall = max(q_ob - q_sur, _ZERO)
        # Default HOLDER (obligated entity) pays penalty (-shortfall * rate)
        penalty = shortfall * rate
        signed = apply_rounding(
            -penalty * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        outcome = (
            PayoffOutcomeType.COMPOSITE
            if (shortfall > _ZERO and self.make_good_surrender_required)
            else PayoffOutcomeType.CASH
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=outcome,
            mode=eval_mode,
            value=signed,
            quantity=shortfall * self.contract_multiplier,
            unit=self.entitlement_identity.unit,
            currency=self.currency,
            diagnostics=(
                f"scheme={self.entitlement_identity.canonical_label}",
                f"shortfall_quantity={format(shortfall.normalize(), 'f')}",
                f"make_good_surrender_required={shortfall > _ZERO and self.make_good_surrender_required}",
            ),
        )
