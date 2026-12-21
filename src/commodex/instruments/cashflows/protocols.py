"""Structural runtime-checkable socket protocols for integrating external data and operational systems."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from ...core.units.currencies import FXFixing
from ..base.protocols import InstrumentProtocol
from .aggregation.enums import NettingRejectionReason, NettingType
from .aggregation.netting import NettingAgreementRule, NettingResult
from .amounts import CashFlowAmount
from .charges.fees import ChargeCalculationRule, ChargeEvaluation
from .enums import CashFlowDirection, CashFlowStatus, CashFlowType, CustomCashFlowType
from .identifiers import CashFlowId, CurrencyCode, InstrumentId, InvoiceId, ObligationId
from .invoicing.models import Invoice
from .metadata import CashFlowMetadata
from .references import PartyReference
from .settlement.allocation import AllocationResult, SettlementObligation
from .settlement.events import SettlementPaymentEvent
from .settlement.reconciliation import ReconciliationReport

if TYPE_CHECKING:
    from .base import CashFlow
    from .context import CashFlowContext
    from .generation.result import CashFlowGenerationResult

__all__ = (
    # Supporting calendar socket
    "CalendarProvider",
    # 13 required cashflow socket protocols
    "CashFlowProtocol",
    "CashFlowGenerator",
    "CashFlowResolver",
    "PaymentScheduleGenerator",
    "CashFlowAmountProvider",
    "FXProvider",
    "PaymentProvider",
    "InvoiceProvider",
    "SettlementProvider",
    "ChargeCalculator",
    "AllocationStrategy",
    "AllocationStrategyProtocol",
    "NettingPolicy",
    "ReconciliationStrategy",
    # Runtime capability detection
    "CASHFLOW_SOCKET_PROTOCOLS",
    "detect_cashflow_capabilities",
)


@runtime_checkable
class CalendarProvider(Protocol):
    """External calendar lookup socket supplying business-day or trading-day calendars."""

    def get_calendar(self, calendar_id: str) -> Any:
        ...


@runtime_checkable
class CashFlowProtocol(Protocol):
    """Common structural interface satisfied by :class:`CashFlow` and compatible custom cashflow records."""

    @property
    def cashflow_id(self) -> CashFlowId: ...

    @property
    def instrument_id(self) -> InstrumentId: ...

    @property
    def cashflow_type(self) -> CashFlowType | CustomCashFlowType: ...

    @property
    def amount(self) -> CashFlowAmount: ...

    @property
    def currency(self) -> CurrencyCode: ...

    @property
    def direction(self) -> CashFlowDirection: ...

    @property
    def payment_date(self) -> date | None: ...

    @property
    def effective_payment_date(self) -> date | None: ...

    @property
    def status(self) -> CashFlowStatus: ...

    @property
    def payer(self) -> PartyReference | None: ...

    @property
    def receiver(self) -> PartyReference | None: ...

    @property
    def signed_amount(self) -> Decimal | None: ...

    @property
    def metadata(self) -> CashFlowMetadata: ...

    @property
    def version(self) -> int: ...


@runtime_checkable
class CashFlowGenerator(Protocol):
    """Generate contractual monetary cashflows for an instrument under a supplied context."""

    def generate(
        self,
        instrument: InstrumentProtocol,
        context: Any,
    ) -> CashFlowGenerationResult:
        ...


@runtime_checkable
class CashFlowResolver(Protocol):
    """Resolve outstanding amount, fixing, FX, or payment-date dependencies on an existing cashflow."""

    def can_resolve(self, cashflow: CashFlow) -> bool:
        ...

    def resolve(self, cashflow: CashFlow, context: CashFlowContext) -> CashFlow:
        ...


@runtime_checkable
class PaymentScheduleGenerator(Protocol):
    """Construct contractual payment schedules over a date range or milestone sequence."""

    def generate_schedule(
        self,
        start_date: date,
        end_date: date,
        *,
        context: CashFlowContext | None = None,
        parameters: Mapping[str, Any] | None = None,
    ) -> tuple[Any, ...]:
        ...


@runtime_checkable
class CashFlowAmountProvider(Protocol):
    """Supply externally determined contractual cashflow amounts (e.g. from clearing or valuation feeds)."""

    def get_amount(
        self,
        cashflow_id: CashFlowId | str,
        *,
        as_of: datetime | None = None,
        context: CashFlowContext | None = None,
    ) -> CashFlowAmount | None:
        ...


@runtime_checkable
class FXProvider(Protocol):
    """Supply applicable FX fixings for an explicit contractual conversion date and source."""

    def get_fx_fixing(
        self,
        source_currency: CurrencyCode | str,
        target_currency: CurrencyCode | str,
        *,
        conversion_date: date,
        required_source: str | None = None,
        as_of: datetime | None = None,
    ) -> FXFixing | None:
        ...


@runtime_checkable
class PaymentProvider(Protocol):
    """Supply actual external monetary payment records (e.g. bank statements, SWIFT/TMS feeds)."""

    def get_payment_events(
        self,
        *,
        instrument_id: InstrumentId | str | None = None,
        cashflow_id: CashFlowId | str | None = None,
        invoice_id: InvoiceId | str | None = None,
        as_of: datetime | None = None,
    ) -> tuple[SettlementPaymentEvent, ...]:
        ...


@runtime_checkable
class InvoiceProvider(Protocol):
    """Supply external commercial, provisional, final, credit/debit, or service invoice records."""

    def get_invoices(
        self,
        *,
        instrument_id: InstrumentId | str | None = None,
        obligation_id: ObligationId | str | None = None,
        invoice_id: InvoiceId | str | None = None,
        as_of: datetime | None = None,
    ) -> tuple[Invoice, ...]:
        ...


@runtime_checkable
class SettlementProvider(Protocol):
    """Supply clearing-house, custodian, or bilateral settlement confirmation events."""

    def get_settlement_confirmations(
        self,
        *,
        instrument_id: InstrumentId | str | None = None,
        cashflow_id: CashFlowId | str | None = None,
        as_of: datetime | None = None,
    ) -> tuple[SettlementPaymentEvent, ...]:
        ...


@runtime_checkable
class ChargeCalculator(Protocol):
    """Calculate configured contractual fees, commissions, duties, taxes, discounts, or rebates."""

    def calculate_charge(
        self,
        rule: ChargeCalculationRule,
        basis_value: Decimal | None,
        *,
        currency: CurrencyCode | str | None = None,
    ) -> ChargeEvaluation:
        ...


@runtime_checkable
class AllocationStrategy(Protocol):
    """Allocate external payment events against contractual settlement obligations."""

    def allocate(
        self,
        obligations: Sequence[SettlementObligation],
        events: Sequence[SettlementPaymentEvent],
        *,
        as_of_date: date,
    ) -> AllocationResult:
        ...


AllocationStrategyProtocol = AllocationStrategy


@runtime_checkable
class NettingPolicy(Protocol):
    """Determine contractual payment netting eligibility and execute validated netting."""

    def is_eligible(
        self,
        cashflow: CashFlow,
        *,
        netting_type: NettingType,
        agreement_rule: NettingAgreementRule | None = None,
    ) -> tuple[bool, tuple[NettingRejectionReason, ...]]:
        ...

    def evaluate_netting(
        self,
        cashflows: Sequence[CashFlow],
        *,
        netting_type: NettingType,
        agreement_rule: NettingAgreementRule | None = None,
    ) -> NettingResult:
        ...


@runtime_checkable
class ReconciliationStrategy(Protocol):
    """Match external payment events to expected contractual obligations and classify discrepancies."""

    def reconcile(
        self,
        obligations: Sequence[SettlementObligation],
        events: Sequence[SettlementPaymentEvent],
        *,
        as_of_date: date,
    ) -> ReconciliationReport:
        ...


CASHFLOW_SOCKET_PROTOCOLS: dict[str, type[Any]] = {
    "CalendarProvider": CalendarProvider,
    "CashFlowProtocol": CashFlowProtocol,
    "CashFlowGenerator": CashFlowGenerator,
    "CashFlowResolver": CashFlowResolver,
    "PaymentScheduleGenerator": PaymentScheduleGenerator,
    "CashFlowAmountProvider": CashFlowAmountProvider,
    "FXProvider": FXProvider,
    "PaymentProvider": PaymentProvider,
    "InvoiceProvider": InvoiceProvider,
    "SettlementProvider": SettlementProvider,
    "ChargeCalculator": ChargeCalculator,
    "AllocationStrategy": AllocationStrategy,
    "NettingPolicy": NettingPolicy,
    "ReconciliationStrategy": ReconciliationStrategy,
}


def detect_cashflow_capabilities(obj: Any) -> tuple[str, ...]:
    """Return the sorted names of all cashflow socket protocols structurally satisfied by `obj`."""
    return tuple(
        name
        for name, proto in sorted(CASHFLOW_SOCKET_PROTOCOLS.items())
        if isinstance(obj, proto)
    )
