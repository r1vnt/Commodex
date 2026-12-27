"""Structural instrument interfaces for providers and capability-specific consumers.

Runtime checks establish member presence only. Consult the instrument's declared
capabilities and contractual terms before relying on a particular behaviour.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from fractions import Fraction
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from .context import InstrumentResolverProtocol

if TYPE_CHECKING:
    from ...core.calendar.types import UTCTimestamp
    from ..lifecycle.types import LifecycleReference
    from .context import (
        InstrumentConstructionContext,
        InstrumentExposureContext,
        InstrumentHistoricalContext,
        InstrumentQuantityContext,
        InstrumentResolutionContext,
        InstrumentValidationContext,
    )
    from .enums import InstrumentType
    from .obligations import ObligationRequirement
    from .optionality import ExerciseRequirement
    from .quantity import ResolvedQuantity
    from .terms import DeliveryTerms
    from .types import (
        CashFlowReference,
        InstrumentCompositionResult,
        InstrumentConstraint,
        InstrumentDependency,
        InstrumentExposure,
        InstrumentId,
        InstrumentLeg,
        InstrumentNotional,
        InstrumentOptionality,
        InstrumentQuantity,
        InstrumentSnapshot,
        InstrumentTerms,
        InstrumentValidationResult,
        InstrumentVersion,
        ObservationRequirement,
        PayoffRequirement,
        SettlementDefinition,
        SpecificationReference,
        UnderlyingReference,
    )
    from .underlying import ResolvedUnderlying


@runtime_checkable
class IdentifiableInstrument(Protocol):
    @property
    def instrument_id(self) -> InstrumentId: ...


@runtime_checkable
class VersionedInstrument(Protocol):
    @property
    def version(self) -> InstrumentVersion: ...


@runtime_checkable
class InstrumentProtocol(IdentifiableInstrument, VersionedInstrument, Protocol):
    """Minimum definition returned by an instrument provider."""

    @property
    def instrument_type(self) -> InstrumentType: ...

    def get_terms(self) -> InstrumentTerms: ...


@runtime_checkable
class ValidatableInstrument(Protocol):
    def validate(self) -> None: ...


@runtime_checkable
class DependencyAwareInstrument(Protocol):
    def get_dependencies(self) -> tuple[InstrumentDependency, ...]: ...


@runtime_checkable
class UnderlyingAwareInstrument(Protocol):
    def get_underlyings(self) -> tuple[UnderlyingReference, ...]: ...


@runtime_checkable
class QuantityAwareInstrument(Protocol):
    def get_quantity_definition(self) -> InstrumentQuantity | None: ...


@runtime_checkable
class NotionalAwareInstrument(Protocol):
    def get_notional_definition(self) -> InstrumentNotional | None: ...


@runtime_checkable
class ExposureAwareInstrument(Protocol):
    def get_contractual_exposure(
        self, *, context: InstrumentExposureContext | None = None,
    ) -> tuple[InstrumentExposure, ...]: ...


@runtime_checkable
class LifecycleAwareInstrument(Protocol):
    def get_lifecycle_reference(self) -> LifecycleReference | None: ...


@runtime_checkable
class SettlementAwareInstrument(Protocol):
    def get_settlement_definition(self) -> SettlementDefinition | None: ...


@runtime_checkable
class ObservableInstrument(Protocol):
    def get_required_observations(self) -> tuple[ObservationRequirement, ...]: ...


@runtime_checkable
class PayoffAwareInstrument(Protocol):
    def get_payoff_requirements(self) -> tuple[PayoffRequirement, ...]: ...


@runtime_checkable
class CashFlowAwareInstrument(Protocol):
    def get_cashflow_requirements(self) -> tuple[CashFlowReference, ...]: ...


@runtime_checkable
class ComposableInstrument(Protocol):
    @property
    def components(self) -> Sequence[InstrumentProtocol]: ...

    @property
    def composition_rule(self) -> str: ...


@runtime_checkable
class SerialisableInstrument(Protocol):
    def to_dict(self) -> Mapping[str, object]: ...


# Contract-specific interfaces describe requirements without executing them.
@runtime_checkable
class LinearInstrumentProtocol(Protocol):
    def get_linear_multiplier(self) -> Decimal | Fraction: ...


@runtime_checkable
class NonLinearInstrumentProtocol(Protocol):
    def get_non_linear_payoff_requirements(self) -> tuple[PayoffRequirement, ...]: ...


@runtime_checkable
class CashSettleableInstrumentProtocol(Protocol):
    def get_cash_settlement_requirements(self) -> tuple[ObligationRequirement, ...]: ...


@runtime_checkable
class PhysicallySettleableInstrumentProtocol(Protocol):
    def get_physical_settlement_requirements(self) -> tuple[ObligationRequirement, ...]: ...


@runtime_checkable
class DeliverableInstrumentProtocol(Protocol):
    def get_delivery_terms(self) -> DeliveryTerms: ...


@runtime_checkable
class ExercisableInstrumentProtocol(Protocol):
    def get_exercise_requirements(self) -> tuple[ExerciseRequirement, ...]: ...


@runtime_checkable
class AssignableInstrumentProtocol(Protocol):
    def get_assignment_requirements(self) -> tuple[ObligationRequirement, ...]: ...


@runtime_checkable
class MultiLegInstrumentProtocol(Protocol):
    def get_legs(self) -> tuple[InstrumentLeg, ...]: ...


@runtime_checkable
class PathDependentInstrumentProtocol(Protocol):
    def get_path_observations(self) -> tuple[ObservationRequirement, ...]: ...


@runtime_checkable
class ContingentInstrumentProtocol(Protocol):
    def get_contingent_obligations(self) -> tuple[ObligationRequirement, ...]: ...


@runtime_checkable
class QuantityOptionalInstrumentProtocol(Protocol):
    def get_quantity_options(self) -> tuple[InstrumentOptionality, ...]: ...


@runtime_checkable
class StorageInstrumentProtocol(Protocol):
    def get_storage_constraints(self) -> tuple[InstrumentConstraint, ...]: ...


@runtime_checkable
class CapacityInstrumentProtocol(Protocol):
    def get_capacity_definition(self) -> InstrumentQuantity: ...


@runtime_checkable
class EntitlementInstrumentProtocol(Protocol):
    def get_entitlement_requirements(self) -> tuple[ObligationRequirement, ...]: ...


@runtime_checkable
class InstrumentProviderProtocol(Protocol):
    @property
    def provider_id(self) -> str: ...

    def get_instrument(
        self, instrument_id: InstrumentId, *, context: InstrumentResolutionContext | None = None,
    ) -> InstrumentProtocol: ...


@runtime_checkable
class InstrumentBuilderProtocol(Protocol):
    def build_instrument(
        self, definition: Mapping[str, object], *, context: InstrumentConstructionContext | None = None,
    ) -> InstrumentProtocol: ...


@runtime_checkable
class InstrumentValidatorProtocol(Protocol):
    def validate_instrument(
        self, instrument: InstrumentProtocol, *, context: InstrumentValidationContext | None = None,
    ) -> InstrumentValidationResult: ...


@runtime_checkable
class InstrumentQuantityResolverProtocol(Protocol):
    def resolve_contract_quantity(
        self, instrument: InstrumentProtocol, *, context: InstrumentQuantityContext | None = None,
    ) -> ResolvedQuantity: ...


@runtime_checkable
class UnderlyingResolverProtocol(Protocol):
    def resolve_underlying_reference(
        self, reference: UnderlyingReference, *, context: InstrumentResolutionContext | None = None,
    ) -> ResolvedUnderlying: ...


@runtime_checkable
class InstrumentDependencyResolverProtocol(Protocol):
    def resolve_dependency(
        self, target_id: str, *, dependency_type: str, version: str | None = None,
        effective_date: date | None = None, as_of: UTCTimestamp | None = None,
    ) -> object | None: ...


@runtime_checkable
class InstrumentCompositionProtocol(Protocol):
    def compose_instruments(
        self, components: Sequence[InstrumentProtocol], *, instrument_id: InstrumentId,
        specification_reference: SpecificationReference,
    ) -> InstrumentCompositionResult: ...


@runtime_checkable
class InstrumentCodecProtocol(Protocol):
    @property
    def type_tag(self) -> str: ...

    def encode(self, instrument: InstrumentProtocol) -> Mapping[str, object]: ...

    def decode(self, payload: Mapping[str, object]) -> InstrumentProtocol: ...


@runtime_checkable
class HistoricalInstrumentProviderProtocol(Protocol):
    """Require explicit effective and knowledge times for historical reads."""

    def get_instrument_as_of(
        self, instrument_id: InstrumentId, *, context: InstrumentHistoricalContext,
    ) -> InstrumentProtocol: ...


@runtime_checkable
class InstrumentSnapshotProviderProtocol(Protocol):
    def get_snapshot(self, snapshot_id: str) -> InstrumentSnapshot: ...


@runtime_checkable
class ElectionProvider(Protocol):
    """Supplies election decisions already made under an instrument's embedded rights.

    Shared by every family (forwards, swaps, later options). It never chooses
    an optimal election: it returns what the holder decided, as known at the
    context's cutoff, in the family's own decision type.
    """

    def get_elections(self, instrument, *, context): ...


__all__ = (
    "AssignableInstrumentProtocol",
    "CapacityInstrumentProtocol",
    "CashFlowAwareInstrument",
    "CashSettleableInstrumentProtocol",
    "ComposableInstrument",
    "ContingentInstrumentProtocol",
    "DeliverableInstrumentProtocol",
    "DependencyAwareInstrument",
    "ElectionProvider",
    "EntitlementInstrumentProtocol",
    "ExercisableInstrumentProtocol",
    "ExposureAwareInstrument",
    "HistoricalInstrumentProviderProtocol",
    "IdentifiableInstrument",
    "InstrumentBuilderProtocol",
    "InstrumentCodecProtocol",
    "InstrumentCompositionProtocol",
    "InstrumentDependencyResolverProtocol",
    "InstrumentProtocol",
    "InstrumentProviderProtocol",
    "InstrumentQuantityResolverProtocol",
    "InstrumentResolverProtocol",
    "InstrumentSnapshotProviderProtocol",
    "InstrumentValidatorProtocol",
    "LifecycleAwareInstrument",
    "LinearInstrumentProtocol",
    "MultiLegInstrumentProtocol",
    "NonLinearInstrumentProtocol",
    "NotionalAwareInstrument",
    "ObservableInstrument",
    "PathDependentInstrumentProtocol",
    "PayoffAwareInstrument",
    "PhysicallySettleableInstrumentProtocol",
    "QuantityAwareInstrument",
    "QuantityOptionalInstrumentProtocol",
    "SerialisableInstrument",
    "SettlementAwareInstrument",
    "StorageInstrumentProtocol",
    "UnderlyingAwareInstrument",
    "UnderlyingResolverProtocol",
    "ValidatableInstrument",
    "VersionedInstrument",
)
