"""Compliance allowance transfer and monetisation payoff (EUA, UKA, CCA, RGGI, NZU) (Section 25.1)."""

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
    EnvironmentalSettlementMode,
    EnvironmentalUnitIdentity,
    ensure_environmental_fungibility,
    resolve_environmental_object,
)

__all__ = ("AllowancePayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class AllowancePayoff(BaseEnvironmentalPayoff):
    """Registry allowance obligation (transfer, cash monetisation, or DVP composite) with strict scheme identity."""

    entitlement_identity: EnvironmentalUnitIdentity
    settlement_mode: EnvironmentalSettlementMode = EnvironmentalSettlementMode.COMPOSITE
    allowance_quantity: Decimal | None = None
    allowance_quantity_key: str | None = None
    contract_price: Decimal | None = None
    contract_price_key: str | None = None
    delivered_identity_key: str | None = None
    require_same_vintage: bool = False

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.entitlement_identity, EnvironmentalUnitIdentity):
            raise TypeError("AllowancePayoff requires an explicit EnvironmentalUnitIdentity")
        sm = (
            self.settlement_mode
            if isinstance(self.settlement_mode, EnvironmentalSettlementMode)
            else EnvironmentalSettlementMode(str(self.settlement_mode))
        )
        object.__setattr__(self, "settlement_mode", sm)
        if self.allowance_quantity is not None:
            q = _exact_decimal(self.allowance_quantity, "allowance_quantity")
            if q < _ZERO:
                raise ValueError("allowance_quantity must be >= 0")
            object.__setattr__(self, "allowance_quantity", q)
        if self.allowance_quantity_key is not None:
            object.__setattr__(self, "allowance_quantity_key", _text(self.allowance_quantity_key, "allowance_quantity_key"))
        if self.allowance_quantity is None and self.allowance_quantity_key is None:
            raise ValueError("AllowancePayoff requires allowance_quantity or allowance_quantity_key")
        if self.contract_price is not None:
            object.__setattr__(self, "contract_price", _exact_decimal(self.contract_price, "contract_price"))
        if self.contract_price_key is not None:
            object.__setattr__(self, "contract_price_key", _text(self.contract_price_key, "contract_price_key"))
        if sm in (EnvironmentalSettlementMode.CASH, EnvironmentalSettlementMode.COMPOSITE):
            if self.contract_price is None and self.contract_price_key is None:
                raise ValueError(f"AllowancePayoff with settlement_mode={sm.value!r} requires contract_price or contract_price_key")
        if self.delivered_identity_key is not None:
            object.__setattr__(self, "delivered_identity_key", _text(self.delivered_identity_key, "delivered_identity_key"))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for name, key in (
            ("allowance_quantity", self.allowance_quantity_key),
            ("contract_price", self.contract_price_key),
            ("delivered_identity", self.delivered_identity_key),
        ):
            if key is not None:
                deps.append(
                    PayoffDependency(
                        dependency_id=f"{self.payoff_id}:{name}",
                        dependency_kind="environmental_observable",
                        target_reference=key,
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
            self.allowance_quantity_key,
            static_value=None if self.allowance_quantity_key is not None else self.allowance_quantity,
            is_parameter=True,
        )
        missing = [] if (ok_q and q is not None) else [self.allowance_quantity_key or "allowance_quantity"]

        px: Decimal | None = None
        if self.settlement_mode in (EnvironmentalSettlementMode.CASH, EnvironmentalSettlementMode.COMPOSITE):
            px, ok_p = resolve_linear_input(
                context,
                self.contract_price_key,
                static_value=None if self.contract_price_key is not None else self.contract_price,
                is_parameter=True,
            )
            if not ok_p or px is None:
                missing.append(self.contract_price_key or "contract_price")

        if missing or q is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.ENTITLEMENT
                if self.settlement_mode is EnvironmentalSettlementMode.ENTITLEMENT_TRANSFER
                else PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        ent_qty = q * self.contract_multiplier * self.position_side.sign
        if self.settlement_mode is EnvironmentalSettlementMode.ENTITLEMENT_TRANSFER:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.ENTITLEMENT,
                mode=eval_mode,
                value=None,
                quantity=ent_qty,
                unit=self.entitlement_identity.unit,
                currency=self.currency,
                diagnostics=(f"entitlement={self.entitlement_identity.canonical_label}",),
            )

        assert px is not None
        cash_val = apply_rounding(
            q * px * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
        )
        outcome = (
            PayoffOutcomeType.CASH
            if self.settlement_mode is EnvironmentalSettlementMode.CASH
            else PayoffOutcomeType.COMPOSITE
        )
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=outcome,
            mode=eval_mode,
            value=cash_val,
            quantity=q * self.contract_multiplier,
            unit=self.entitlement_identity.unit,
            currency=self.currency,
            diagnostics=(
                f"entitlement={self.entitlement_identity.canonical_label}",
                f"settlement_mode={self.settlement_mode.value}",
            ),
        )
