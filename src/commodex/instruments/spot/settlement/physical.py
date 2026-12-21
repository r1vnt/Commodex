"""Immutable coordination of delivery evidence and independent monetary obligations."""

from dataclasses import dataclass, replace

from ...cashflows.invoicing import Invoice
from ...cashflows.enums import CashFlowType
from ...lifecycle.types import LifecycleEvent
from ..contracts import SpotContract
from ..delivery import (
    DeliveryFailureResult, DeliveryLocations, InspectionEvidence, SpotDeliveryObligation,
    apply_acceptance, compute_delivery_progress, create_delivery_obligation,
    record_delivery_failure, record_inspection,
)
from ..enums import DeliveryMechanism, PaymentMethod, SettlementMethod, SpotContractType
from ..exceptions import (
    InvalidSettlementTermsError,
    MissingSpotInputError, SpotValidationError,
)
from ..results.pricing_result import PriceStatus
from .monetary import SpotPayment, build_spot_payment
from .payment_terms import PaymentCondition, SettlementConditions
from .registry_transfer import registry_obligation
from .warehouse_transfer import warehouse_obligation


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotSettlement:
    contract: SpotContract
    delivery: SpotDeliveryObligation
    conditions: SettlementConditions
    payments: tuple[SpotPayment, ...] = ()
    invoices: tuple[Invoice, ...] = ()
    events: tuple[LifecycleEvent, ...] = ()
    inspections: tuple[InspectionEvidence, ...] = ()
    failures: tuple[DeliveryFailureResult, ...] = ()

    def __post_init__(self):
        if not isinstance(self.conditions, SettlementConditions):
            raise TypeError("Expected settlement conditions")
        for name, cls in (("payments", SpotPayment), ("invoices", Invoice), ("events", LifecycleEvent),
                          ("inspections", InspectionEvidence), ("failures", DeliveryFailureResult)):
            values = tuple(getattr(self, name))
            if not all(isinstance(value, cls) for value in values):
                raise TypeError(f"Invalid {name}")
            object.__setattr__(self, name, values)
        state = self.delivery.state
        instrument = self.contract.instrument
        if (state.instrument_id != instrument.instrument_id or self.delivery.contract_id != instrument.contract_id
                or self.delivery.contract_version != self.contract.version):
            raise SpotValidationError("Delivery belongs to another contract")
        ids = {state.obligation_id}
        flows = {}
        adjusted = set()
        for item in self.payments:
            flow = item.cashflow
            if item.contract != self.contract or flow.instrument_id != state.instrument_id:
                raise SpotValidationError("Payment belongs to another contract")
            if not flow.obligation_id or flow.obligation_id in ids or flow.cashflow_id in flows:
                raise InvalidSettlementTermsError("Distinct cashflow and obligation identifiers are required")
            if flow.cashflow_type == CashFlowType.TRUE_UP:
                prior = flow.metadata.revision.prior_cashflow_id
                if prior in adjusted or prior not in flows or flows[prior].pricing.status != PriceStatus.PROVISIONAL:
                    raise SpotValidationError("Each adjustment needs its own preceding provisional payment")
                adjusted.add(prior)
            ids.add(flow.obligation_id)
            flows[flow.cashflow_id] = item

    @property
    def progress(self):
        return compute_delivery_progress(self.delivery.state)

    def with_payment(self, payment):
        return replace(self, payments=(*self.payments, payment))

    def with_delivery(self, action):
        state = self.delivery.state
        if action.state.obligation_id != state.obligation_id or action.state.instrument_id != state.instrument_id:
            raise SpotValidationError("Unrelated delivery action")
        if self.contract.instrument.contract_type == SpotContractType.CERTIFICATE:
            raise SpotValidationError("Link externally confirmed registry settlement")
        return replace(self, delivery=replace(self.delivery, state=action.state), events=(*self.events, action.event))

    def record_delivery(self, **record):
        if self.contract.instrument.contract_type == SpotContractType.CERTIFICATE:
            raise SpotValidationError("Link externally confirmed registry settlement")
        return self.with_delivery(self.delivery.record(**record))

    def inspect(self, evidence, *, source_id):
        inspection = evidence.inspection
        state = self.delivery.state
        if (inspection.instrument_id != state.instrument_id
                or not any(r.delivery_id == inspection.delivery_id for r in state.active_records())
                or any(e.inspection.inspection_id == inspection.inspection_id for e in self.inspections)):
            raise SpotValidationError("Unmatched or duplicate inspection")
        event = record_inspection(state, inspection, source_id=source_id)
        return replace(self, inspections=(*self.inspections, evidence), events=(*self.events, event))

    def decide_acceptance(self, evidence, decision, **details):
        if evidence not in self.inspections:
            raise MissingSpotInputError("Record the corresponding inspection first")
        return self.with_delivery(apply_acceptance(self.delivery.state, evidence, decision, **details))

    def record_failure(self, **details):
        result = record_delivery_failure(self.delivery.state, **details)
        return replace(self, failures=(*self.failures, result), events=(*self.events, result.event))


def settlement_delivery(contract, *, delivery_id, **delivery):
    """Resolve performance independently of the monetary release conditions."""
    instrument = contract.instrument
    kind = instrument.contract_type
    nested = instrument.settlement_terms.settlement_definition
    if nested and nested.settlement_method != instrument.settlement_terms.settlement_method:
        raise InvalidSettlementTermsError("Conflicting settlement mechanisms")
    if kind == SpotContractType.CERTIFICATE:
        plan = registry_obligation(contract, obligation_id=delivery_id, **delivery)
    elif kind == SpotContractType.WAREHOUSE_RECEIPT:
        plan = warehouse_obligation(contract, obligation_id=delivery_id, **delivery)
    elif kind == SpotContractType.PHYSICAL and instrument.settlement_terms.settlement_method in (
        SettlementMethod.PHYSICAL_DELIVERY, SettlementMethod.TITLE_TRANSFER
    ):
        terms = instrument.delivery_terms
        if terms.location_reference:
            delivery.setdefault("locations", DeliveryLocations(commercial=terms.location_reference))
        if "locations" not in delivery:
            raise MissingSpotInputError("Supply a contractual delivery point")
        if "mechanism" not in delivery:
            if not terms.delivery_mechanism:
                raise MissingSpotInputError("Supply a delivery mechanism")
            delivery["mechanism"] = DeliveryMechanism(terms.delivery_mechanism)
        plan = create_delivery_obligation(contract, obligation_id=delivery_id, **delivery)
    else:
        raise InvalidSettlementTermsError("Expected physical, registry or warehouse spot settlement")
    return plan


def bind_settlement(contract, plan, conditions, payments=()):
    instrument = contract.instrument
    default = {PaymentMethod.ADVANCE: PaymentCondition.ADVANCE, PaymentMethod.INVOICE: PaymentCondition.INVOICE,
               PaymentMethod.DELIVERY: PaymentCondition.AGAINST_DELIVERY}.get(instrument.payment_method)
    if conditions is None:
        if default is None:
            raise MissingSpotInputError("Supply the contractual payment condition")
        conditions = SettlementConditions(condition=default)
    elif default == PaymentCondition.ADVANCE and conditions.condition != default:
        raise SpotValidationError("Settlement conflicts with advance payment terms")
    return SpotSettlement(contract=contract, delivery=plan, payments=payments, conditions=conditions)


def create_spot_settlement(contract, *, delivery_id, conditions=None, payments=(), **delivery):
    """Create the physical side immediately, even when monetary determination is pending."""
    plan = settlement_delivery(contract, delivery_id=delivery_id, **delivery)
    return bind_settlement(contract, plan, conditions, payments)


def build_spot_settlement(contract, *, delivery_id, payment_id, cashflow_id, conditions=None,
                          payment_date=None, pricing_inputs=None, **delivery):
    """Generate one delivery and one independently dated consideration obligation."""
    plan = create_spot_settlement(contract, delivery_id=delivery_id, conditions=conditions, **delivery)
    inputs = dict(pricing_inputs or {})
    if plan.delivery.instalment_id and "payable_quantity" not in inputs:
        raise MissingSpotInputError("Specify the instalment's payable quantity")
    payment = build_spot_payment(contract, cashflow_id=cashflow_id, obligation_id=payment_id,
                                 payment_date=payment_date, **inputs)
    return plan.with_payment(payment)
