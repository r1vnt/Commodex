"""Immutable evaluation context wiring external provider sockets, policies, and temporal cutoffs."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, TypeAlias

from ...core.calendar.types import UTCTimestamp
from ...core.conventions.enums import MissingDataPolicy
from ..observables.context import ObservationContext
from ..specifications.identifiers import _text
from .amounts import AmountPrecisionPolicy
from .currency.rounding import RoundingSchedule
from .identifiers import SpecificationVersion
from .protocols import (
    AllocationStrategy,
    CalendarProvider,
    CashFlowAmountProvider,
    ChargeCalculator,
    FXProvider,
    InvoiceProvider,
    NettingPolicy,
    PaymentProvider,
    ReconciliationStrategy,
    SettlementProvider,
)
from .references import PartyReference

__all__ = (
    "RoundingPolicy",
    "MissingDataPolicy",
    "ObservationContext",
    "CashFlowContext",
)

RoundingPolicy: TypeAlias = RoundingSchedule | AmountPrecisionPolicy


def _req_utc(dt: datetime | UTCTimestamp, name: str) -> datetime:
    if isinstance(dt, UTCTimestamp):
        return dt.value
    if isinstance(dt, datetime):
        return UTCTimestamp(dt).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


def _check_socket(value: Any, proto: type[Any], field_name: str) -> None:
    if value is not None and not isinstance(value, proto):
        raise TypeError(
            f"CashFlowContext.{field_name} must implement {proto.__name__} protocol, "
            f"got {type(value).__name__}"
        )


@dataclass(frozen=True, kw_only=True)
class CashFlowContext:
    """Unified evaluation context injecting external data providers, policies, and point-in-time cutoffs.

    Reuses :class:`commodex.instruments.observables.context.ObservationContext` and
    :class:`commodex.core.conventions.enums.MissingDataPolicy`, and validates every supplied
    provider against its runtime-checkable socket protocol from :mod:`cashflows.protocols`.
    """

    as_of: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    observation_context: ObservationContext = field(default_factory=ObservationContext)
    calendar_provider: CalendarProvider | None = None
    settlement_provider: SettlementProvider | None = None
    fx_provider: FXProvider | None = None
    payment_provider: PaymentProvider | None = None
    invoice_provider: InvoiceProvider | None = None
    amount_provider: CashFlowAmountProvider | None = None
    charge_calculator: ChargeCalculator | None = None
    allocation_strategy: AllocationStrategy | None = None
    netting_policy: NettingPolicy | None = None
    reconciliation_strategy: ReconciliationStrategy | None = None
    rounding_policy: RoundingPolicy = field(default_factory=RoundingSchedule)
    missing_data_policy: MissingDataPolicy = MissingDataPolicy.DEFER
    scenario_id: str | None = None
    knowledge_time: datetime | None = None
    perspective_party: PartyReference | None = None
    specification_version: SpecificationVersion | None = None
    attributes: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        as_of_utc = _req_utc(self.as_of, "as_of")
        kt_utc = _req_utc(self.knowledge_time, "knowledge_time") if self.knowledge_time is not None else as_of_utc
        if not isinstance(self.observation_context, ObservationContext):
            raise TypeError(
                f"observation_context must be an ObservationContext, got {type(self.observation_context).__name__}"
            )
        _check_socket(self.calendar_provider, CalendarProvider, "calendar_provider")
        _check_socket(self.settlement_provider, SettlementProvider, "settlement_provider")
        _check_socket(self.fx_provider, FXProvider, "fx_provider")
        _check_socket(self.payment_provider, PaymentProvider, "payment_provider")
        _check_socket(self.invoice_provider, InvoiceProvider, "invoice_provider")
        _check_socket(self.amount_provider, CashFlowAmountProvider, "amount_provider")
        _check_socket(self.charge_calculator, ChargeCalculator, "charge_calculator")
        _check_socket(self.allocation_strategy, AllocationStrategy, "allocation_strategy")
        _check_socket(self.netting_policy, NettingPolicy, "netting_policy")
        _check_socket(self.reconciliation_strategy, ReconciliationStrategy, "reconciliation_strategy")

        if not isinstance(self.rounding_policy, (RoundingSchedule, AmountPrecisionPolicy)):
            raise TypeError(
                f"rounding_policy must be a RoundingSchedule or AmountPrecisionPolicy, "
                f"got {type(self.rounding_policy).__name__}"
            )
        mdp = (
            self.missing_data_policy
            if isinstance(self.missing_data_policy, MissingDataPolicy)
            else MissingDataPolicy(str(self.missing_data_policy))
        )

        object.__setattr__(self, "as_of", as_of_utc)
        object.__setattr__(self, "knowledge_time", kt_utc)
        object.__setattr__(self, "missing_data_policy", mdp)
        if self.scenario_id is not None:
            object.__setattr__(self, "scenario_id", _text(self.scenario_id, "scenario_id"))
        if self.specification_version is not None and not isinstance(self.specification_version, SpecificationVersion):
            object.__setattr__(
                self, "specification_version", SpecificationVersion(str(self.specification_version))
            )
        object.__setattr__(
            self,
            "attributes",
            MappingProxyType({str(k): v for k, v in sorted(self.attributes.items(), key=lambda kv: str(kv[0]))})
            if self.attributes
            else MappingProxyType({}),
        )

    @property
    def is_scenario_mode(self) -> bool:
        return self.scenario_id is not None

    def at(
        self,
        as_of: datetime | UTCTimestamp,
        *,
        knowledge_time: datetime | UTCTimestamp | None = None,
    ) -> CashFlowContext:
        """Derive an immutable context pinned to a new UTC `as_of` (and optional `knowledge_time`)."""
        as_of_utc = _req_utc(as_of, "as_of")
        kt_utc = _req_utc(knowledge_time, "knowledge_time") if knowledge_time is not None else as_of_utc
        return replace(
            self,
            as_of=as_of_utc,
            knowledge_time=kt_utc,
            observation_context=replace(self.observation_context, as_of=as_of_utc),
        )

    def for_scenario(self, scenario_id: str) -> CashFlowContext:
        """Derive an immutable scenario-tagged context."""
        return replace(self, scenario_id=_text(scenario_id, "scenario_id"))
