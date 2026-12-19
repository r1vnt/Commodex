"""Certificate/credit retirement and compliance surrender payoff (Section 25.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from ...observables.environmental.retirement import RetirementObservation
from ...observables.environmental.surrender import SurrenderObservation
from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import BaseEnvironmentalPayoff, EnvironmentalUnitIdentity, resolve_environmental_object

__all__ = (
    "RetirementActionKind",
    "RetirementPayoff",
)

_ZERO = Decimal("0")


class RetirementActionKind(StrEnum):
    """Distinguishes voluntary/beneficiary retirement from regulatory compliance surrender."""

    RETIREMENT = "retirement"
    SURRENDER = "surrender"


@dataclass(frozen=True, kw_only=True)
class RetirementPayoff(BaseEnvironmentalPayoff):
    """Tracks contractual retirement/surrender confirmation, retirement service fee, or unretired shortfall penalty."""

    entitlement_identity: EnvironmentalUnitIdentity
    action_kind: RetirementActionKind = RetirementActionKind.RETIREMENT
    required_quantity: Decimal
    confirmed_retirement_key: str  # Resolves RetirementObservation, SurrenderObservation, or confirmed Decimal
    service_fee_per_unit: Decimal = _ZERO
    unretired_shortfall_rate: Decimal = _ZERO  # Contractual penalty per unretired unit

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.entitlement_identity, EnvironmentalUnitIdentity):
            raise TypeError("RetirementPayoff requires an explicit EnvironmentalUnitIdentity")
        ak = (
            self.action_kind
            if isinstance(self.action_kind, RetirementActionKind)
            else RetirementActionKind(str(self.action_kind))
        )
        object.__setattr__(self, "action_kind", ak)
        rq = _exact_decimal(self.required_quantity, "required_quantity")
        if rq < _ZERO:
            raise ValueError("required_quantity must be >= 0")
        object.__setattr__(self, "required_quantity", rq)
        object.__setattr__(self, "confirmed_retirement_key", _text(self.confirmed_retirement_key, "confirmed_retirement_key"))
        for attr in ("service_fee_per_unit", "unretired_shortfall_rate"):
            v = _exact_decimal(getattr(self, attr), attr)
            if v < _ZERO:
                raise ValueError(f"{attr} must be >= 0")
            object.__setattr__(self, attr, v)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        return (
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:retirement_confirmation",
                dependency_kind="environmental_observable",
                target_reference=self.confirmed_retirement_key,
            ),
        )

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        raw, ok = resolve_environmental_object(context, self.confirmed_retirement_key)
        retired_qty: Decimal | None = None
        if ok and isinstance(raw, (RetirementObservation, SurrenderObservation)):
            if raw.registry_reference and raw.registry_reference != self.entitlement_identity.registry_id:
                raise ValueError(
                    f"Retirement/Surrender registry {raw.registry_reference!r} != {self.entitlement_identity.registry_id!r}"
                )
            retired_qty = raw.retired_quantity if isinstance(raw, RetirementObservation) else raw.surrendered_quantity
        else:
            val, ok_v = resolve_linear_input(context, self.confirmed_retirement_key)
            if ok_v:
                retired_qty = val

        if retired_qty is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.ENTITLEMENT,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.confirmed_retirement_key,),
            )

        shortfall = max(self.required_quantity - retired_qty, _ZERO)
        net_cash = retired_qty * self.service_fee_per_unit - shortfall * self.unretired_shortfall_rate
        signed = apply_rounding(
            net_cash * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.COMPOSITE,
            mode=eval_mode,
            value=signed,
            quantity=retired_qty * self.contract_multiplier,
            unit=self.entitlement_identity.unit,
            currency=self.currency,
            diagnostics=(
                f"action={self.action_kind.value}",
                f"entitlement={self.entitlement_identity.canonical_label}",
                f"retired_quantity={format(retired_qty.normalize(), 'f')}",
                f"unretired_shortfall={format(shortfall.normalize(), 'f')}",
            ),
        )
