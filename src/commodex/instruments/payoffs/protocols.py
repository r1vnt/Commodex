"""External provider protocols and resolution context for custom and versioned payoffs.

Note: Numerical backend selection is deliberately omitted from :class:`PayoffResolutionContext`
so contractual payoff selection remains strictly independent of numerical backend choice.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from types import MappingProxyType
from typing import Any, Protocol, runtime_checkable

from .enums import PayoffType
from .base import PayoffProtocol as PayoffProtocol
from .types import PayoffResult, PayoffState
from .expressions.base import ExpressionNode
from .types import PayoffDefinition, PayoffExpression, _freeze_mapping, _opt_text, _opt_utc

__all__ = (
    "PayoffResolutionContext",
    "PayoffDefinitionProvider",
    "PayoffExpressionProvider",
    "PayoffImplementationProvider",
    "PayoffListableProvider",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class PayoffResolutionContext:
    """Multi-dimensional contractual resolution criteria (independent of numerical backend selection).

    Supports resolution by:
    - Canonical payoff ID
    - Payoff type
    - Explicit version
    - Instrument specification reference
    - Contractual parameters
    - Effective date
    - Knowledge time
    - Required capabilities
    - Registered custom definitions / provider ID
    """

    payoff_id: str | None = None
    payoff_type: PayoffType | str | None = None
    version: str | None = None
    specification_reference: str | None = None
    contractual_parameters: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    effective_date: date | None = None
    knowledge_time: datetime | None = None
    required_capabilities: frozenset[str] = frozenset()
    provider_id: str | None = None
    allow_custom_definitions: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "payoff_id", _opt_text(self.payoff_id, "payoff_id"))
        if self.payoff_type is not None:
            pt = self.payoff_type if isinstance(self.payoff_type, PayoffType) else PayoffType(str(self.payoff_type))
            object.__setattr__(self, "payoff_type", pt)
        object.__setattr__(self, "version", _opt_text(self.version, "version"))
        object.__setattr__(
            self, "specification_reference", _opt_text(self.specification_reference, "specification_reference")
        )
        object.__setattr__(
            self, "contractual_parameters", _freeze_mapping(self.contractual_parameters, "contractual_parameters")
        )
        if self.effective_date is not None and type(self.effective_date) is not date:
            raise TypeError("effective_date must be a datetime.date or None")
        object.__setattr__(self, "knowledge_time", _opt_utc(self.knowledge_time, "knowledge_time"))
        object.__setattr__(
            self, "required_capabilities", frozenset(str(c) for c in self.required_capabilities)
        )
        object.__setattr__(self, "provider_id", _opt_text(self.provider_id, "provider_id"))
        if not isinstance(self.allow_custom_definitions, bool):
            raise TypeError("allow_custom_definitions must be a bool")


@runtime_checkable
class PayoffDefinitionProvider(Protocol):
    """External provider socket supplying proprietary or bespoke contractual payoff definitions."""

    @property
    def provider_id(self) -> str: ...

    def get_payoff_definition(
        self,
        payoff_id: str,
        *,
        context: PayoffResolutionContext | None = None,
    ) -> PayoffDefinition: ...


@runtime_checkable
class PayoffExpressionProvider(Protocol):
    """External provider socket supplying declarative payoff expression ASTs."""

    @property
    def provider_id(self) -> str: ...

    def get_expression(
        self,
        expression_id: str,
        *,
        context: PayoffResolutionContext | None = None,
    ) -> ExpressionNode | PayoffExpression: ...


@runtime_checkable
class PayoffImplementationProvider(Protocol):
    """Provider supplying trusted application-code payoff implementations."""

    @property
    def provider_id(self) -> str: ...

    def get_implementation(
        self,
        implementation_id: str,
        *,
        context: PayoffResolutionContext | None = None,
    ) -> Any: ...


@runtime_checkable
class PayoffListableProvider(Protocol):
    """Optional capability for providers that can enumerate available payoff IDs."""

    def list_payoff_ids(self) -> tuple[str, ...]: ...


PayoffProviderProtocol = PayoffDefinitionProvider


@runtime_checkable
class PayoffDefinitionProtocol(Protocol):
    @property
    def payoff_id(self) -> str: ...

    @property
    def payoff_type(self) -> PayoffType: ...

    @property
    def version(self) -> str: ...


@runtime_checkable
class PayoffExpressionProtocol(Protocol):
    def children(self) -> tuple[ExpressionNode, ...]: ...

    def to_dict(self) -> dict: ...


@runtime_checkable
class PayoffEvaluatorProtocol(Protocol):
    def evaluate(self, payoff: Any, context: Any = None) -> Any: ...


@runtime_checkable
class ScalarPayoffProtocol(Protocol):
    def evaluate(self, context: Any) -> PayoffResult: ...


@runtime_checkable
class TerminalPayoffProtocol(Protocol):
    def evaluate_terminal(self, context: Any) -> PayoffResult: ...


@runtime_checkable
class PeriodicPayoffProtocol(Protocol):
    def evaluate_period(self, period: Any, context: Any) -> PayoffResult: ...


@runtime_checkable
class PathDependentPayoffProtocol(Protocol):
    def evaluate_path(self, path: Any, context: Any) -> PayoffResult: ...


@runtime_checkable
class StateDependentPayoffProtocol(Protocol):
    def evaluate_state(self, state: PayoffState, context: Any) -> PayoffResult: ...


@runtime_checkable
class CompositePayoffProtocol(Protocol):
    def get_component_payoffs(self) -> tuple[Any, ...]: ...


@runtime_checkable
class ConditionalPayoffProtocol(Protocol):
    def evaluate_condition(self, context: Any) -> Any: ...


@runtime_checkable
class PayoffRequirementProvider(Protocol):
    def get_requirements(self) -> tuple[Any, ...]: ...


@runtime_checkable
class PayoffStateTransitionProtocol(Protocol):
    def transition(self, state: PayoffState, context: Any) -> PayoffState: ...


@runtime_checkable
class PayoffDependencyResolverProtocol(Protocol):
    def resolve_dependencies(self, payoff: Any, context: Any) -> Any: ...


@runtime_checkable
class PayoffNumericalBackendProtocol(Protocol):
    def asarray(self, values: Any) -> Any: ...


@runtime_checkable
class VectorisedPayoffProtocol(Protocol):
    def evaluate_vectorised(self, inputs: Any) -> Any: ...


@runtime_checkable
class BatchPayoffEvaluatorProtocol(Protocol):
    def evaluate_many(self, requests: Any) -> Any: ...


@runtime_checkable
class PayoffValidatorProtocol(Protocol):
    def validate(self, payoff: Any) -> Any: ...


@runtime_checkable
class PayoffCodecProtocol(Protocol):
    def encode(self, payoff: Any) -> Mapping[str, Any]: ...

    def decode(self, payload: Mapping[str, Any]) -> Any: ...


@runtime_checkable
class PayoffSnapshotProtocol(Protocol):
    @property
    def snapshot_id(self) -> str: ...


__all__ += (
    "PayoffProtocol", "PayoffProviderProtocol",
    "PayoffDefinitionProtocol",
    "PayoffExpressionProtocol",
    "PayoffEvaluatorProtocol",
    "ScalarPayoffProtocol",
    "TerminalPayoffProtocol",
    "PeriodicPayoffProtocol",
    "PathDependentPayoffProtocol",
    "StateDependentPayoffProtocol",
    "CompositePayoffProtocol",
    "ConditionalPayoffProtocol",
    "PayoffRequirementProvider",
    "PayoffStateTransitionProtocol",
    "PayoffDependencyResolverProtocol",
    "PayoffNumericalBackendProtocol",
    "VectorisedPayoffProtocol",
    "BatchPayoffEvaluatorProtocol",
    "PayoffValidatorProtocol",
    "PayoffCodecProtocol",
    "PayoffSnapshotProtocol",
)
