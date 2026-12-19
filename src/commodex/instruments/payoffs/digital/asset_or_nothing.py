"""Asset-or-nothing digital payoff supporting cash-equivalent ``Q * S_T * 1_A`` or typed asset delivery (Section 10.2)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ...specifications.identifiers import _text
from ..enums import EvaluationStatus, PayoffOutcomeType
from ..linear.base import (
    _extract_mode,
    apply_quotation_scale,
    resolve_linear_input,
    validate_contract_multiplier,
)
from ..primitives.types import _exact_decimal
from ..types import PayoffDependency, PayoffResult
from .base import (
    AssetDeliveryMode,
    BaseDigitalPayoff,
    EntitlementAssetOutcome,
    PhysicalAssetOutcome,
)
from .threshold import ThresholdCondition, TriggerStatus, evaluate_threshold

__all__ = ("AssetOrNothingPayoff",)


@dataclass(frozen=True, kw_only=True)
class AssetOrNothingPayoff(BaseDigitalPayoff):
    """Asset-or-nothing digital: cash-equivalent ``Q * S_T * 1_A``, or typed physical / entitlement delivery (Section 10.2)."""

    condition: ThresholdCondition
    quantity: Decimal | None = None
    quantity_reference: str | None = None
    contract_multiplier: Decimal = Decimal("1")
    delivery_mode: AssetDeliveryMode = AssetDeliveryMode.CASH_EQUIVALENT
    asset_reference: str | None = None
    quantity_unit: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.condition, ThresholdCondition):
            raise TypeError("condition must be a ThresholdCondition")
        q = _exact_decimal(self.quantity, "quantity") if self.quantity is not None else None
        if q is not None and q < Decimal("0"):
            raise ValueError("quantity must be >= 0")
        object.__setattr__(self, "quantity", q)
        if self.quantity_reference is not None:
            object.__setattr__(self, "quantity_reference", _text(self.quantity_reference, "quantity_reference"))
        if self.quantity is None and self.quantity_reference is None:
            raise ValueError("AssetOrNothingPayoff requires either quantity or quantity_reference")
        object.__setattr__(self, "contract_multiplier", validate_contract_multiplier(self.contract_multiplier))
        dm = (
            self.delivery_mode
            if isinstance(self.delivery_mode, AssetDeliveryMode)
            else AssetDeliveryMode(str(self.delivery_mode))
        )
        object.__setattr__(self, "delivery_mode", dm)
        if self.asset_reference is not None:
            object.__setattr__(self, "asset_reference", _text(self.asset_reference, "asset_reference"))
        if dm in (AssetDeliveryMode.PHYSICAL_DELIVERY, AssetDeliveryMode.ENTITLEMENT_DELIVERY) and self.asset_reference is None:
            raise ValueError(f"delivery_mode={dm.value!r} requires an explicit asset_reference")

    def get_dependencies(self) -> tuple[PayoffDependency, ...]:
        deps = [
            PayoffDependency(
                dependency_id=f"{self.payoff_id}:asset_price",
                dependency_kind="observable",
                target_reference=self.condition.observable_key,
            )
        ]
        if self.quantity_reference is not None:
            deps.append(
                PayoffDependency(
                    dependency_id=f"{self.payoff_id}:quantity",
                    dependency_kind="observable",
                    target_reference=self.quantity_reference,
                )
            )
        return tuple(deps)

    def evaluate_delivery_outcome(
        self, context: Any
    ) -> PhysicalAssetOutcome | EntitlementAssetOutcome | None:
        """Return typed physical or entitlement delivery outcome (None if cash-equivalent or unconfirmed)."""
        if self.delivery_mode is AssetDeliveryMode.CASH_EQUIVALENT:
            return None
        ev = evaluate_threshold(self.condition, context)
        if ev.status is TriggerStatus.UNCONFIRMED:
            return None
        q_val, ok_q = resolve_linear_input(context, self.quantity_reference, static_value=self.quantity)
        if not ok_q or q_val is None:
            return None
        total_qty = (q_val * self.contract_multiplier) if ev.is_triggered else Decimal("0")
        assert self.asset_reference is not None
        if self.delivery_mode is AssetDeliveryMode.PHYSICAL_DELIVERY:
            return PhysicalAssetOutcome(
                triggered=ev.is_triggered,
                commodity_reference=self.asset_reference,
                quantity=total_qty,
                quantity_unit=self.quantity_unit,
                settlement_timing=self.settlement_timing,
            )
        return EntitlementAssetOutcome(
            triggered=ev.is_triggered,
            entitlement_reference=self.asset_reference,
            quantity=total_qty,
            quantity_unit=self.quantity_unit,
            settlement_timing=self.settlement_timing,
        )

    def evaluate(self, context: Any) -> PayoffResult:
        mode = _extract_mode(context)
        ev = evaluate_threshold(self.condition, context)
        q_val, ok_q = resolve_linear_input(context, self.quantity_reference, static_value=self.quantity)

        if ev.status is TriggerStatus.UNCONFIRMED:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                outcome_type=(
                    PayoffOutcomeType.CASH
                    if self.delivery_mode is AssetDeliveryMode.CASH_EQUIVALENT
                    else (
                        PayoffOutcomeType.QUANTITY
                        if self.delivery_mode is AssetDeliveryMode.PHYSICAL_DELIVERY
                        else PayoffOutcomeType.ENTITLEMENT
                    )
                ),
                mode=mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=ev.unresolved_keys,
                diagnostics=(f"trigger_status={ev.status.value}",),
            )

        if not ok_q or q_val is None:
            return PayoffResult(
                payoff_id=self.payoff_id,
                status=EvaluationStatus.UNRESOLVED,
                mode=mode,
                value=None,
                currency=self.currency,
                unresolved_requirements=(self.quantity_reference or "quantity",),
            )

        total_qty = q_val * self.contract_multiplier

        if self.delivery_mode is AssetDeliveryMode.CASH_EQUIVALENT:
            if not ev.is_triggered:
                return self._build_cash_digital_result(
                    trigger_status=ev.status,
                    payout_amount=Decimal("0"),
                    mode=mode,
                    context=context,
                )
            assert ev.observed_value is not None
            s_eff = apply_quotation_scale(ev.observed_value, self.quotation_scale)
            return self._build_cash_digital_result(
                trigger_status=ev.status,
                payout_amount=total_qty * s_eff,
                mode=mode,
                extra_diagnostics=(f"asset_price={format(s_eff.normalize(), 'f')}",),
                context=context,
            )

        # Physical or entitlement delivery: MUST NOT automatically pay cash-equivalent!
        out_type = (
            PayoffOutcomeType.QUANTITY
            if self.delivery_mode is AssetDeliveryMode.PHYSICAL_DELIVERY
            else PayoffOutcomeType.ENTITLEMENT
        )
        delivered_qty = total_qty if ev.is_triggered else Decimal("0")
        return PayoffResult(
            payoff_id=self.payoff_id,
            status=EvaluationStatus.COMPLETE,
            outcome_type=out_type,
            mode=mode,
            value=None,
            quantity=delivered_qty,
            currency=self.currency,
            unit=self.quantity_unit,
            diagnostics=(
                f"trigger_status={ev.status.value}",
                f"delivery_mode={self.delivery_mode.value}",
                f"asset_reference={self.asset_reference}",
                f"settlement_timing={self.settlement_timing.value}",
            ),
        )
