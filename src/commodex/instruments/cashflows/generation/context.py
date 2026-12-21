"""Immutable calculation context supplying observations, events, schedules, and prior state to cashflow generators."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any

from ....core.calendar.types import UTCTimestamp
from ..base import CashFlow
from ..currency.rounding import RoundingSchedule
from ..identifiers import ObligationId, SpecificationVersion
from ..references import PartyReference
from .inputs import (
    ContractualFormulaInput,
    DeliveryObligationInput,
    ExerciseOutcomeInput,
    ExternalPaymentInput,
    LifecycleEventInput,
    PayoffOutcomeInput,
    RevisedObservationInput,
    ScheduledPaymentInput,
)

__all__ = ("CashFlowContext",)


def _req_utc(dt: datetime | UTCTimestamp, name: str) -> datetime:
    if isinstance(dt, UTCTimestamp):
        return dt.value
    if isinstance(dt, datetime):
        return UTCTimestamp(dt).value
    raise TypeError(f"{name} must be a timezone-aware datetime or UTCTimestamp")


@dataclass(frozen=True, kw_only=True)
class CashFlowContext:
    """Point-in-time evaluation context consumed by :class:`CashFlowGenerator` implementations."""

    evaluation_time: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    knowledge_time: datetime | None = None
    perspective_party: PartyReference | None = None
    payoff_outcomes: tuple[PayoffOutcomeInput, ...] = ()
    lifecycle_events: tuple[LifecycleEventInput, ...] = ()
    payment_schedule_entries: tuple[ScheduledPaymentInput, ...] = ()
    delivery_obligations: tuple[DeliveryObligationInput, ...] = ()
    exercise_outcomes: tuple[ExerciseOutcomeInput, ...] = ()
    contractual_formulas: tuple[ContractualFormulaInput, ...] = ()
    external_payment_records: tuple[ExternalPaymentInput, ...] = ()
    revised_observations: tuple[RevisedObservationInput, ...] = ()
    prior_cashflows: tuple[CashFlow, ...] = ()
    cancelled_obligation_ids: frozenset[ObligationId] = frozenset()
    rounding_schedule: RoundingSchedule | None = None
    specification_version: SpecificationVersion | None = None
    attributes: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        et = _req_utc(self.evaluation_time, "evaluation_time")
        kt = _req_utc(self.knowledge_time, "knowledge_time") if self.knowledge_time is not None else et
        object.__setattr__(self, "evaluation_time", et)
        object.__setattr__(self, "knowledge_time", kt)
        object.__setattr__(self, "payoff_outcomes", tuple(self.payoff_outcomes))
        object.__setattr__(self, "lifecycle_events", tuple(self.lifecycle_events))
        object.__setattr__(self, "payment_schedule_entries", tuple(self.payment_schedule_entries))
        object.__setattr__(self, "delivery_obligations", tuple(self.delivery_obligations))
        object.__setattr__(self, "exercise_outcomes", tuple(self.exercise_outcomes))
        object.__setattr__(self, "contractual_formulas", tuple(self.contractual_formulas))
        object.__setattr__(self, "external_payment_records", tuple(self.external_payment_records))
        object.__setattr__(self, "revised_observations", tuple(self.revised_observations))
        object.__setattr__(self, "prior_cashflows", tuple(self.prior_cashflows))
        cancelled = frozenset(
            oid if isinstance(oid, ObligationId) else ObligationId(str(oid))
            for oid in self.cancelled_obligation_ids
        )
        object.__setattr__(self, "cancelled_obligation_ids", cancelled)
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
