"""Voluntary and compliance carbon offset / removal credit payoff with verification guards (Section 25.1)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...observables.environmental.types import (
    CarbonCreditCategory,
    RemovalMethod,
    VerificationStatus,
)
from ...observables.environmental.validation import VERIFIED_STATUSES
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

__all__ = ("CarbonOffsetPayoff",)

_ZERO = Decimal("0")


@dataclass(frozen=True, kw_only=True)
class CarbonOffsetPayoff(BaseEnvironmentalPayoff):
    """Carbon offset / CDR credit settlement enforcing registry identity, vintage, and external verification."""

    entitlement_identity: EnvironmentalUnitIdentity
    credit_category: CarbonCreditCategory
    removal_method: RemovalMethod | None = None
    settlement_mode: EnvironmentalSettlementMode = EnvironmentalSettlementMode.COMPOSITE
    credit_quantity: Decimal | None = None
    credit_quantity_key: str | None = None
    price_per_credit: Decimal | None = None
    price_per_credit_key: str | None = None
    delivered_identity_key: str | None = None
    verification_status_key: str | None = None
    require_verified: bool = True
    require_same_vintage: bool = True

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.entitlement_identity, EnvironmentalUnitIdentity):
            raise TypeError("CarbonOffsetPayoff requires an explicit EnvironmentalUnitIdentity")
        cc = (
            self.credit_category
            if isinstance(self.credit_category, CarbonCreditCategory)
            else CarbonCreditCategory(str(self.credit_category))
        )
        object.__setattr__(self, "credit_category", cc)
        if self.removal_method is not None:
            rm = (
                self.removal_method
                if isinstance(self.removal_method, RemovalMethod)
                else RemovalMethod(str(self.removal_method))
            )
            object.__setattr__(self, "removal_method", rm)
        sm = (
            self.settlement_mode
            if isinstance(self.settlement_mode, EnvironmentalSettlementMode)
            else EnvironmentalSettlementMode(str(self.settlement_mode))
        )
        object.__setattr__(self, "settlement_mode", sm)
        if self.credit_quantity is not None:
            q = _exact_decimal(self.credit_quantity, "credit_quantity")
            if q < _ZERO:
                raise ValueError("credit_quantity must be >= 0")
            object.__setattr__(self, "credit_quantity", q)
        if self.credit_quantity_key is not None:
            object.__setattr__(self, "credit_quantity_key", _text(self.credit_quantity_key, "credit_quantity_key"))
        if self.credit_quantity is None and self.credit_quantity_key is None:
            raise ValueError("CarbonOffsetPayoff requires credit_quantity or credit_quantity_key")
        if self.price_per_credit is not None:
            object.__setattr__(self, "price_per_credit", _exact_decimal(self.price_per_credit, "price_per_credit"))
        if self.price_per_credit_key is not None:
            object.__setattr__(self, "price_per_credit_key", _text(self.price_per_credit_key, "price_per_credit_key"))
        if sm in (EnvironmentalSettlementMode.CASH, EnvironmentalSettlementMode.COMPOSITE):
            if self.price_per_credit is None and self.price_per_credit_key is None:
                raise ValueError("CarbonOffsetPayoff requires price_per_credit or price_per_credit_key for cash/composite settlement")
        if self.delivered_identity_key is not None:
            object.__setattr__(self, "delivered_identity_key", _text(self.delivered_identity_key, "delivered_identity_key"))
        if self.verification_status_key is not None:
            object.__setattr__(self, "verification_status_key", _text(self.verification_status_key, "verification_status_key"))

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps: list[PayoffDependency] = []
        for name, key in (
            ("credit_quantity", self.credit_quantity_key),
            ("price_per_credit", self.price_per_credit_key),
            ("delivered_identity", self.delivered_identity_key),
            ("verification_status", self.verification_status_key),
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
                    outcome_type=PayoffOutcomeType.COMPOSITE,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=(self.delivered_identity_key,),
                )
            ensure_environmental_fungibility(
                self.entitlement_identity, del_id, require_same_vintage=self.require_same_vintage
            )

        if self.verification_status_key is not None:
            raw_ver, ok_v = resolve_environmental_object(context, self.verification_status_key)
            if not ok_v or raw_ver is None:
                return PayoffResult(
                    payoff_id=self.payoff_id,
                    status=EvaluationStatus.UNRESOLVED,
                    outcome_type=PayoffOutcomeType.COMPOSITE,
                    mode=eval_mode,
                    value=None,
                    currency=self.currency,
                    unresolved_requirements=(self.verification_status_key,),
                )
            ver = raw_ver if isinstance(raw_ver, VerificationStatus) else VerificationStatus(str(raw_ver))
            if self.require_verified and ver not in VERIFIED_STATUSES:
                raise ValueError(
                    f"Carbon offset verification status {ver.value!r} does not satisfy require_verified=True"
                )

        q, ok_q = resolve_linear_input(
            context,
            self.credit_quantity_key,
            static_value=None if self.credit_quantity_key is not None else self.credit_quantity,
            is_parameter=True,
        )
        missing = [] if (ok_q and q is not None) else [self.credit_quantity_key or "credit_quantity"]

        px: Decimal | None = None
        if self.settlement_mode in (EnvironmentalSettlementMode.CASH, EnvironmentalSettlementMode.COMPOSITE):
            px, ok_p = resolve_linear_input(
                context,
                self.price_per_credit_key,
                static_value=None if self.price_per_credit_key is not None else self.price_per_credit,
                is_parameter=True,
            )
            if not ok_p or px is None:
                missing.append(self.price_per_credit_key or "price_per_credit")

        if missing or q is None:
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
                quantity=q * self.contract_multiplier * self.position_side.sign,
                unit=self.entitlement_identity.unit,
                currency=self.currency,
                diagnostics=(
                    f"offset={self.entitlement_identity.canonical_label}",
                    f"credit_category={self.credit_category.value}",
                ),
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
                f"offset={self.entitlement_identity.canonical_label}",
                f"credit_category={self.credit_category.value}",
            ),
        )
