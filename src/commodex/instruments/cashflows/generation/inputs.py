"""Typed input descriptors for all eight cashflow generation sources."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from types import MappingProxyType
from typing import Any

from ...payoffs.types import PayoffResult
from ...specifications.identifiers import _text
from ..amounts import AmountAssumption
from ..enums import (
    AmountCertainty,
    CashFlowType,
    CustomCashFlowType,
    EconomicPurpose,
    SettlementMethod,
)
from ..identifiers import (
    CashFlowId,
    CommodityId,
    CurrencyCode,
    LegId,
    LifecycleEventId,
    LocationId,
    ObligationId,
    PaymentId,
)
from ..money import _exact_decimal
from ..references import PartyReference, PayoffReference
from .enums import NonMonetaryOutcomeKind, RevisionHandlingMode

__all__ = (
    "PayoffOutcomeInput",
    "LifecycleEventInput",
    "ScheduledPaymentInput",
    "DeliveryObligationInput",
    "ExerciseOutcomeInput",
    "ContractualFormulaInput",
    "ExternalPaymentInput",
    "RevisedObservationInput",
)

_ZERO = Decimal("0")


def _freeze(m: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not m:
        return MappingProxyType({})
    return MappingProxyType({str(k): v for k, v in sorted(m.items(), key=lambda kv: str(kv[0]))})


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffOutcomeInput:
    """Payoff evaluation outcome to convert into a monetary cashflow obligation."""

    obligation_key: str
    payoff_result: PayoffResult
    currency: CurrencyCode | str
    cashflow_type: CashFlowType | CustomCashFlowType
    nominal_payer: PartyReference
    nominal_receiver: PartyReference
    payment_date: date | None
    determination_date: date | None = None
    accrual_start: date | None = None
    accrual_end: date | None = None
    obligation_id: ObligationId | str | None = None
    leg_id: LegId | str | None = None
    payoff_reference: PayoffReference | None = None
    formula: str | None = None
    economic_purpose: EconomicPurpose | None = None
    scenario_id: str | None = None
    required_observations: tuple[str, ...] = ()
    non_monetary_description: str | None = None
    non_monetary_kind: NonMonetaryOutcomeKind | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "obligation_key", _text(self.obligation_key, "obligation_key"))
        if not isinstance(self.payoff_result, PayoffResult):
            raise TypeError(f"Expected PayoffResult, got {type(self.payoff_result).__name__}")


@dataclass(frozen=True, slots=True, kw_only=True)
class LifecycleEventInput:
    """Lifecycle event triggering a monetary cashflow (e.g., termination fee, amendment fee, cancellation)."""

    event_id: LifecycleEventId | str
    event_type: str
    event_date: date | None
    obligation_key: str
    currency: CurrencyCode | str
    cashflow_type: CashFlowType | CustomCashFlowType
    payer: PartyReference
    receiver: PartyReference
    payment_date: date | None
    amount: Decimal | None = None
    event_occurred: bool = True
    cancels_obligation_id: ObligationId | str | None = None
    obligation_id: ObligationId | str | None = None
    leg_id: LegId | str | None = None
    economic_purpose: EconomicPurpose | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        eid = self.event_id if isinstance(self.event_id, LifecycleEventId) else LifecycleEventId(str(self.event_id))
        object.__setattr__(self, "event_id", eid)
        object.__setattr__(self, "event_type", _text(self.event_type, "event_type"))
        object.__setattr__(self, "obligation_key", _text(self.obligation_key, "obligation_key"))
        if self.amount is not None:
            object.__setattr__(self, "amount", _exact_decimal(self.amount, "LifecycleEventInput.amount"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ScheduledPaymentInput:
    """Periodic contractual payment entry produced by a payment schedule."""

    schedule_key: str
    currency: CurrencyCode | str
    cashflow_type: CashFlowType | CustomCashFlowType
    payer: PartyReference
    receiver: PartyReference
    payment_date: date | None
    accrual_start: date | None = None
    accrual_end: date | None = None
    amount: Decimal | None = None
    certainty: AmountCertainty = AmountCertainty.KNOWN
    assumptions: tuple[AmountAssumption, ...] = ()
    outstanding_inputs: tuple[str, ...] = ()
    unresolved_date_reason: str | None = None
    obligation_id: ObligationId | str | None = None
    leg_id: LegId | str | None = None
    economic_purpose: EconomicPurpose | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "schedule_key", _text(self.schedule_key, "schedule_key"))
        c = self.certainty if isinstance(self.certainty, AmountCertainty) else AmountCertainty(str(self.certainty))
        object.__setattr__(self, "certainty", c)
        if self.amount is not None:
            object.__setattr__(self, "amount", _exact_decimal(self.amount, "ScheduledPaymentInput.amount"))
        assumptions = tuple(self.assumptions)
        for a in assumptions:
            if not isinstance(a, AmountAssumption):
                raise TypeError(f"assumptions must contain AmountAssumption instances, got {type(a).__name__}")
        object.__setattr__(self, "assumptions", assumptions)
        if c is AmountCertainty.ESTIMATED and self.amount is not None and not assumptions:
            raise ValueError(
                f"Schedule entry {self.schedule_key!r} has an estimated amount but no assumptions; "
                "an estimate must declare what it assumes"
            )


@dataclass(frozen=True, slots=True, kw_only=True)
class DeliveryObligationInput:
    """Physical commodity delivery obligation producing purchase/sale cash consideration + non-monetary transfer."""

    delivery_key: str
    commodity_id: CommodityId | str
    currency: CurrencyCode | str
    buyer: PartyReference
    seller: PartyReference
    payment_date: date | None
    delivered_quantity: Decimal | None
    quantity_unit: str
    unit_price: Decimal | None
    is_provisional: bool = False
    delivery_confirmed: bool = True
    cashflow_type: CashFlowType = CashFlowType.DELIVERY_PAYMENT
    location_id: LocationId | str | None = None
    delivery_start: date | None = None
    delivery_end: date | None = None
    obligation_id: ObligationId | str | None = None
    leg_id: LegId | str | None = None
    missing_observations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "delivery_key", _text(self.delivery_key, "delivery_key"))
        object.__setattr__(self, "quantity_unit", _text(self.quantity_unit, "quantity_unit"))
        if self.delivered_quantity is not None:
            q = _exact_decimal(self.delivered_quantity, "delivered_quantity")
            if q < _ZERO:
                raise ValueError("delivered_quantity must be >= 0")
            object.__setattr__(self, "delivered_quantity", q)
        if self.unit_price is not None:
            object.__setattr__(self, "unit_price", _exact_decimal(self.unit_price, "unit_price"))


@dataclass(frozen=True, slots=True, kw_only=True)
class ExerciseOutcomeInput:
    """Option/swing exercise outcome producing monetary settlement, premium, or rebate and/or non-monetary position."""

    exercise_key: str
    currency: CurrencyCode | str
    holder: PartyReference
    writer: PartyReference
    payment_date: date | None
    exercise_confirmed: bool = True
    cash_settlement_amount: Decimal | None = None
    cashflow_type: CashFlowType = CashFlowType.EXERCISE_SETTLEMENT
    settlement_is_physical_or_position: bool = False
    resulting_position_description: str | None = None
    obligation_id: ObligationId | str | None = None
    leg_id: LegId | str | None = None
    missing_observations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "exercise_key", _text(self.exercise_key, "exercise_key"))
        if self.cash_settlement_amount is not None:
            object.__setattr__(
                self,
                "cash_settlement_amount",
                _exact_decimal(self.cash_settlement_amount, "cash_settlement_amount"),
            )


@dataclass(frozen=True, slots=True, kw_only=True)
class ContractualFormulaInput:
    """Fixed, floating, or contingent contractual formula producing a cashflow or conditional/formula obligation."""

    formula_key: str
    formula_expression: str
    currency: CurrencyCode | str
    cashflow_type: CashFlowType | CustomCashFlowType
    payer: PartyReference
    receiver: PartyReference
    payment_date: date | None
    evaluated_amount: Decimal | None = None
    is_conditional: bool = False
    condition_expression: str | None = None
    condition_satisfied: bool | None = None
    outstanding_inputs: tuple[str, ...] = ()
    obligation_id: ObligationId | str | None = None
    leg_id: LegId | str | None = None
    economic_purpose: EconomicPurpose | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "formula_key", _text(self.formula_key, "formula_key"))
        object.__setattr__(self, "formula_expression", _text(self.formula_expression, "formula_expression"))
        if self.evaluated_amount is not None:
            object.__setattr__(
                self,
                "evaluated_amount",
                _exact_decimal(self.evaluated_amount, "evaluated_amount"),
            )


@dataclass(frozen=True, slots=True, kw_only=True)
class ExternalPaymentInput:
    """External payment record serving strictly as settlement evidence (NEVER a new economic obligation)."""

    payment_id: PaymentId | str
    target_cashflow_id: CashFlowId | str | None = None
    target_obligation_id: ObligationId | str | None = None
    payer: PartyReference
    receiver: PartyReference
    payment_date: date
    amount: Decimal
    currency: CurrencyCode | str
    settlement_method: SettlementMethod = SettlementMethod.CASH_WIRE
    external_reference: str | None = None

    def __post_init__(self) -> None:
        pid = self.payment_id if isinstance(self.payment_id, PaymentId) else PaymentId(str(self.payment_id))
        if type(self.payment_date) is not date:
            raise TypeError("ExternalPaymentInput.payment_date must be a datetime.date")
        amt = _exact_decimal(self.amount, "ExternalPaymentInput.amount")
        if amt <= _ZERO:
            raise ValueError("ExternalPaymentInput.amount must be > 0")
        object.__setattr__(self, "payment_id", pid)
        object.__setattr__(self, "amount", amt)
        if self.target_cashflow_id is not None and not isinstance(self.target_cashflow_id, CashFlowId):
            object.__setattr__(self, "target_cashflow_id", CashFlowId(str(self.target_cashflow_id)))
        if self.target_obligation_id is not None and not isinstance(self.target_obligation_id, ObligationId):
            object.__setattr__(self, "target_obligation_id", ObligationId(str(self.target_obligation_id)))


@dataclass(frozen=True, slots=True, kw_only=True)
class RevisedObservationInput:
    """Revised market fixing, meter reading, or assay updating an already-determined cashflow."""

    revision_key: str
    prior_cashflow_id: CashFlowId | str
    revised_amount: Decimal
    currency: CurrencyCode | str
    payment_date: date | None
    observation_reference: str
    revision_reason: str
    handling_mode: RevisionHandlingMode = RevisionHandlingMode.DELTA_ADJUSTMENT
    adjustment_cashflow_type: CashFlowType = CashFlowType.ADJUSTMENT
    attributes: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "revision_key", _text(self.revision_key, "revision_key"))
        cid = (
            self.prior_cashflow_id
            if isinstance(self.prior_cashflow_id, CashFlowId)
            else CashFlowId(str(self.prior_cashflow_id))
        )
        hm = (
            self.handling_mode
            if isinstance(self.handling_mode, RevisionHandlingMode)
            else RevisionHandlingMode(str(self.handling_mode))
        )
        object.__setattr__(self, "prior_cashflow_id", cid)
        object.__setattr__(self, "revised_amount", _exact_decimal(self.revised_amount, "revised_amount"))
        object.__setattr__(self, "observation_reference", _text(self.observation_reference, "observation_reference"))
        object.__setattr__(self, "revision_reason", _text(self.revision_reason, "revision_reason"))
        object.__setattr__(self, "handling_mode", hm)
        object.__setattr__(self, "attributes", _freeze(self.attributes))
