"""Registry certificate/entitlement transfer obligation payoff with strict fungibility check (Section 25.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import _extract_mode, apply_rounding, resolve_linear_input
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    BaseEnvironmentalPayoff,
    EnvironmentalUnitIdentity,
    ensure_environmental_fungibility,
    resolve_environmental_object,
)

__all__ = ("CertificateTransferPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class CertificateTransferPayoff(BaseEnvironmentalPayoff):
    """Registry transfer obligation (entitlement-only or DVP with explicit delivery-versus-payment amount)."""

    entitlement_identity: EnvironmentalUnitIdentity
    transfer_quantity: Decimal | None = None
    transfer_quantity_key: str | None = None
    delivered_identity_key: str | None = None
    require_same_vintage: bool = True
    dvp_price_per_unit: Decimal | None = None  # If provided, produces COMPOSITE (entitlement + cash)
    registry_fee: Decimal = _ZERO

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.entitlement_identity, EnvironmentalUnitIdentity):
            raise TypeError("CertificateTransferPayoff requires an explicit EnvironmentalUnitIdentity")
        if self.transfer_quantity is not None:
            tq = _exact_decimal(self.transfer_quantity, "transfer_quantity")
            if tq < _ZERO:
                raise ValueError("transfer_quantity must be >= 0")
            object.__setattr__(self, "transfer_quantity", tq)
        if self.transfer_quantity_key is not None:
            object.__setattr__(self, "transfer_quantity_key", _text(self.transfer_quantity_key, "transfer_quantity_key"))
        if self.transfer_quantity is None and self.transfer_quantity_key is None:
            raise ValueError("CertificateTransferPayoff requires transfer_quantity or transfer_quantity_key")
        if self.delivered_identity_key is not None:
            object.__setattr__(self, "delivered_identity_key", _text(self.delivered_identity_key, "delivered_identity_key"))
        if self.dvp_price_per_unit is not None:
            object.__setattr__(self, "dvp_price_per_unit", _exact_decimal(self.dvp_price_per_unit, "dvp_price_per_unit"))
        rf = _exact_decimal(self.registry_fee, "registry_fee")
        if rf < _ZERO:
            raise ValueError("registry_fee must be >= 0")
        object.__setattr__(self, "registry_fee", rf)

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        if self.transfer_quantity_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:transfer_quantity",
                    dependency_kind="environmental_observable",
                    target_reference=self.transfer_quantity_key,
                )
            )
        if self.delivered_identity_key is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:delivered_identity",
                    dependency_kind="environmental_observable",
                    target_reference=self.delivered_identity_key,
                )
            )
        return tuple(deps)

    def evaluate(self, context: Any) -> PayoffResult:
        eval_mode = _extract_mode(context)
        if self.delivered_identity_key is not None:
            del_id, ok_id = resolve_environmental_object(context, self.delivered_identity_key)
            if not ok_id or del_id is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.UNRESOLVED,
                    outcome_type=PayoffOutcomeType.ENTITLEMENT,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=(self.delivered_identity_key,),
                )
            ensure_environmental_fungibility(
                self.entitlement_identity, del_id, require_same_vintage=self.require_same_vintage
            )

        q, ok_q = resolve_linear_input(
            context,
            self.transfer_quantity_key,
            static_value=None if self.transfer_quantity_key is not None else self.transfer_quantity,
            is_parameter=True,
        )
        if not ok_q or q is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.ENTITLEMENT,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.transfer_quantity_key or "transfer_quantity",),
            )

        if self.dvp_price_per_unit is None and self.registry_fee == _ZERO:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.ENTITLEMENT,
                mode=eval_mode,
                value=None,
                quantity=q * self.contract_multiplier * self.position_side.sign,
                unit=self.entitlement_identity.unit,
                currency=self.currency,
                diagnostics=(f"registry_transfer={self.entitlement_identity.canonical_label}",),
            )

        cash = (q * (self.dvp_price_per_unit or _ZERO) + self.registry_fee) * self.contract_multiplier * self.position_side.sign
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=PayoffOutcomeType.COMPOSITE,
            mode=eval_mode,
            value=apply_rounding(cash, self.rounding, unit=self.currency),
            quantity=q * self.contract_multiplier,
            unit=self.entitlement_identity.unit,
            currency=self.currency,
            diagnostics=(f"registry_transfer={self.entitlement_identity.canonical_label}",),
        )
