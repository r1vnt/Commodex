"""Renewable fuel compliance credit payoff (RINs D3/D4/D5/D6, LCFS, RTFC) (Section 25.1)."""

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

__all__ = ("RenewableFuelCreditPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class RenewableFuelCreditPayoff(BaseEnvironmentalPayoff):
    """Biofuel/low-carbon fuel credit payoff ``Q_credits = Q_fuel * equivalence_factor`` (RINs, LCFS, RTFC)."""

    entitlement_identity: EnvironmentalUnitIdentity  # Encodes scheme + D-code / credit class + vintage
    settlement_mode: EnvironmentalSettlementMode = EnvironmentalSettlementMode.COMPOSITE
    fuel_volume_key: str | None = None
    credit_quantity: Decimal | None = None
    credit_quantity_key: str | None = None
    equivalence_factor: Decimal = Decimal("1")  # Externally supplied RIN equivalence (e.g. 1.5/1.7) or CI credit factor
    equivalence_factor_key: str | None = None
    credit_price: Decimal | None = None
    credit_price_key: str | None = None
    delivered_identity_key: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.entitlement_identity, EnvironmentalUnitIdentity):
            raise TypeError("RenewableFuelCreditPayoff requires an explicit EnvironmentalUnitIdentity")
        sm = (
            self.settlement_mode
            if isinstance(self.settlement_mode, EnvironmentalSettlementMode)
            else EnvironmentalSettlementMode(str(self.settlement_mode))
        )
        object.__setattr__(self, "settlement_mode", sm)
        if self.fuel_volume_key is not None:
            object.__setattr__(self, "fuel_volume_key", _text(self.fuel_volume_key, "fuel_volume_key"))
        if self.credit_quantity is not None:
            cq = _exact_decimal(self.credit_quantity, "credit_quantity")
            if cq < _ZERO:
                raise ValueError("credit_quantity must be >= 0")
            object.__setattr__(self, "credit_quantity", cq)
        if self.credit_quantity_key is not None:
            object.__setattr__(self, "credit_quantity_key", _text(self.credit_quantity_key, "credit_quantity_key"))
        if self.fuel_volume_key is None and self.credit_quantity is None and self.credit_quantity_key is None:
            raise ValueError("RenewableFuelCreditPayoff requires fuel_volume_key, credit_quantity, or credit_quantity_key")
        ef = _exact_decimal(self.equivalence_factor, "equivalence_factor")
        if ef < _ZERO:
            raise ValueError("equivalence_factor must be >= 0")
        object.__setattr__(self, "equivalence_factor", ef)
        if self.equivalence_factor_key is not None:
            object.__setattr__(self, "equivalence_factor_key", _text(self.equivalence_factor_key, "equivalence_factor_key"))
        if self.credit_price is not None:
            object.__setattr__(self, "credit_price", _exact_decimal(self.credit_price, "credit_price"))
        if self.credit_price_key is not None:
            object.__setattr__(self, "credit_price_key", _text(self.credit_price_key, "credit_price_key"))
        if sm in (EnvironmentalSettlementMode.CASH, EnvironmentalSettlementMode.COMPOSITE):
            if self.credit_price is None and self.credit_price_key is None:
                raise ValueError("Cash/composite settlement requires credit_price or credit_price_key")
        if self.delivered_identity_key is not None:
            object.__setattr__(self, "delivered_identity_key", _text(self.delivered_identity_key, "delivered_identity_key"))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for name, key in (
            ("fuel_volume", self.fuel_volume_key),
            ("credit_quantity", self.credit_quantity_key),
            ("equivalence_factor", self.equivalence_factor_key),
            ("credit_price", self.credit_price_key),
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
            ensure_environmental_fungibility(self.entitlement_identity, del_id, require_same_vintage=True)

        missing: list[str] = []
        q_cred: Decimal | None = None
        if self.fuel_volume_key is not None:
            vol, ok_v = resolve_linear_input(context, self.fuel_volume_key)
            ef, ok_ef = resolve_linear_input(
                context,
                self.equivalence_factor_key,
                static_value=None if self.equivalence_factor_key is not None else self.equivalence_factor,
                is_parameter=True,
            )
            if not ok_v or vol is None:
                missing.append(self.fuel_volume_key)
            if not ok_ef or ef is None:
                missing.append(self.equivalence_factor_key or "equivalence_factor")
            if vol is not None and ef is not None:
                q_cred = vol * ef
        else:
            q_cred, ok_q = resolve_linear_input(
                context,
                self.credit_quantity_key,
                static_value=None if self.credit_quantity_key is not None else self.credit_quantity,
                is_parameter=True,
            )
            if not ok_q or q_cred is None:
                missing.append(self.credit_quantity_key or "credit_quantity")

        px: Decimal | None = None
        if self.settlement_mode in (EnvironmentalSettlementMode.CASH, EnvironmentalSettlementMode.COMPOSITE):
            px, ok_p = resolve_linear_input(
                context,
                self.credit_price_key,
                static_value=None if self.credit_price_key is not None else self.credit_price,
                is_parameter=True,
            )
            if not ok_p or px is None:
                missing.append(self.credit_price_key or "credit_price")

        if missing or q_cred is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=PayoffOutcomeType.COMPOSITE,
                mode=eval_mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=tuple(missing),
            )

        if self.settlement_mode is EnvironmentalSettlementMode.ENTITLEMENT_TRANSFER:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.COMPLETE,
                outcome_type=PayoffOutcomeType.ENTITLEMENT,
                mode=eval_mode,
                value=None,
                quantity=q_cred * self.contract_multiplier * self.position_side.sign,
                unit=self.entitlement_identity.unit,
                currency=self.currency,
                diagnostics=(f"fuel_credit={self.entitlement_identity.canonical_label}",),
            )

        assert px is not None
        cash_val = apply_rounding(
            q_cred * px * self.contract_multiplier * self.position_side.sign, self.rounding, unit=self.currency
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
            quantity=q_cred * self.contract_multiplier,
            unit=self.entitlement_identity.unit,
            currency=self.currency,
            diagnostics=(f"fuel_credit={self.entitlement_identity.canonical_label}",),
        )
