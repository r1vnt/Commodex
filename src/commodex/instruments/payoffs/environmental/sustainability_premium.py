"""Sustainability / green commodity premium payoff gated on external attestation (Section 25.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...observables.environmental.sustainability import SustainabilityObservation
from ...observables.environmental.types import SustainabilityStatus
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseEnvironmentalPayoff, resolve_environmental_object

__all__ = (
    "QUALIFYING_SUSTAINABILITY_STATUSES",
    "SustainabilityPremiumPayoff",
)

_ZERO = Decimal("0")
QUALIFYING_SUSTAINABILITY_STATUSES = frozenset(
    {
        SustainabilityStatus.CERTIFIED,
    }
)


@dataclass(frozen=True, kw_only=True)
class SustainabilityPremiumPayoff(BaseEnvironmentalPayoff):
    """Contractual sustainability/green premium paid when external attestation confirms qualifying status."""

    commodity_quantity_key: str
    sustainability_status_key: str  # Resolves SustainabilityObservation or SustainabilityStatus
    fixed_premium_per_unit: Decimal | None = None
    percentage_premium: Decimal | None = None  # Fraction of reference_price_key
    reference_price_key: str | None = None
    required_scheme: str | None = None  # e.g. "ISCC_EU", "RSPO", "ASI"
    qualifying_statuses: tuple[SustainabilityStatus, ...] = (SustainabilityStatus.CERTIFIED,)

    def __post_init__(self) -> None:
        super().__post_init__()
        object.__setattr__(self, "commodity_quantity_key", _text(self.commodity_quantity_key, "commodity_quantity_key"))
        object.__setattr__(
            self, "sustainability_status_key", _text(self.sustainability_status_key, "sustainability_status_key")
        )
        if self.fixed_premium_per_unit is not None:
            fp = _exact_decimal(self.fixed_premium_per_unit, "fixed_premium_per_unit")
            if fp < _ZERO:
                raise ValueError("fixed_premium_per_unit must be >= 0")
            object.__setattr__(self, "fixed_premium_per_unit", fp)
        if self.percentage_premium is not None:
            pp = _exact_decimal(self.percentage_premium, "percentage_premium")
            if pp < _ZERO:
                raise ValueError("percentage_premium must be >= 0")
            object.__setattr__(self, "percentage_premium", pp)
            if self.reference_price_key is None:
                raise ValueError("percentage_premium requires reference_price_key")
        if self.reference_price_key is not None:
            object.__setattr__(self, "reference_price_key", _text(self.reference_price_key, "reference_price_key"))
        if self.fixed_premium_per_unit is None and self.percentage_premium is None:
            raise ValueError("SustainabilityPremiumPayoff requires fixed_premium_per_unit or percentage_premium")
        if self.required_scheme is not None:
            object.__setattr__(self, "required_scheme", _text(self.required_scheme, "required_scheme"))
        qs = tuple(
            s if isinstance(s, SustainabilityStatus) else SustainabilityStatus(str(s)) for s in self.qualifying_statuses
        )
        object.__setattr__(self, "qualifying_statuses", qs)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:quantity",
                dependency_kind="observable",
                target_reference=self.commodity_quantity_key,
            ),
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:sustainability",
                dependency_kind="environmental_observable",
                target_reference=self.sustainability_status_key,
            ),
        ]
        if self.reference_price_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:reference_price",
                    dependency_kind="observable",
                    target_reference=self.reference_price_key,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        raw_sus, ok_s = resolve_environmental_object(context, self.sustainability_status_key)
        q, ok_q = resolve_linear_input(context, self.commodity_quantity_key)
        missing = [
            *([] if (ok_s and raw_sus is not None) else [self.sustainability_status_key]),
            *([] if (ok_q and q is not None) else [self.commodity_quantity_key]),
        ]
        ref_px: Decimal | None = None
        if self.percentage_premium is not None:
            ref_px, ok_p = resolve_linear_input(context, self.reference_price_key)
            if not ok_p or ref_px is None:
                missing.append(self.reference_price_key or "reference_price")

        if missing or raw_sus is None or q is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        scheme_ok = True
        if isinstance(raw_sus, SustainabilityObservation):
            att_status = raw_sus.sustainability_status
            if self.required_scheme is not None and raw_sus.scheme_reference != self.required_scheme:
                scheme_ok = False
        else:
            att_status = (
                raw_sus if isinstance(raw_sus, SustainabilityStatus) else SustainabilityStatus(str(raw_sus))
            )

        if att_status in (SustainabilityStatus.UNASSESSED, SustainabilityStatus.PROVISIONAL):
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.CASH,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.sustainability_status_key,),
                diagnostics=(f"sustainability_status={att_status.value}",),
            )

        qualifies = scheme_ok and (att_status in self.qualifying_statuses)
        if not qualifies:
            prem_amt = _ZERO
        else:
            unit_prem = self.fixed_premium_per_unit or _ZERO
            if self.percentage_premium is not None and ref_px is not None:
                unit_prem += ref_px * self.percentage_premium
            prem_amt = q * unit_prem

        signed = apply_rounding(
            prem_amt * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.CASH,
            mode=eval_mode,
            value=signed,
            quantity=q * self.contract_multiplier,
            currency=self.currency,
            unit=self.currency,
            diagnostics=(
                f"sustainability_status={att_status.value}",
                f"qualifies={qualifies}",
            ),
        )
