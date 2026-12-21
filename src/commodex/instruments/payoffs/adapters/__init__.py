"""External payoff provider adapters with security allowlisting and snapshot isolation."""

from __future__ import annotations

from .base import (
    FORBIDDEN_EXECUTABLE_KEYS,
    BasePayoffAdapter,
    check_external_payload_security,
    definition_from_external_mapping,
)
from .composite import CompositePayoffAdapter, ProviderConflictPolicy
from .custom import CustomPayoffAdapter
from .expression_provider import ExpressionProviderAdapter
from .json import (
    JsonPayoffAdapter,
    deserialise_payoff_definition_json,
    serialise_payoff_definition_json,
)
from .mapping import MappingPayoffAdapter
from .memory import InMemoryPayoffAdapter
from .payoff_provider import PayoffProviderAdapter
from .protocols import (
    PayoffAdapterProtocol,
    PayoffDefinitionProvider,
    PayoffExpressionProvider,
    PayoffImplementationProvider,
    PayoffListableProvider,
    PayoffResolutionContext,
)
from .snapshot import SnapshotPayoffAdapter
from .validation import (
    AdapterValidationIssue,
    AdapterValidationReport,
    validate_external_config_payload,
    validate_payoff_adapter,
)

__all__ = (
    "FORBIDDEN_EXECUTABLE_KEYS",
    "check_external_payload_security",
    "definition_from_external_mapping",
    "BasePayoffAdapter",
    "PayoffResolutionContext",
    "PayoffDefinitionProvider",
    "PayoffExpressionProvider",
    "PayoffImplementationProvider",
    "PayoffListableProvider",
    "PayoffAdapterProtocol",
    "InMemoryPayoffAdapter",
    "MappingPayoffAdapter",
    "serialise_payoff_definition_json",
    "deserialise_payoff_definition_json",
    "JsonPayoffAdapter",
    "SnapshotPayoffAdapter",
    "ProviderConflictPolicy",
    "CompositePayoffAdapter",
    "ExpressionProviderAdapter",
    "PayoffProviderAdapter",
    "CustomPayoffAdapter",
    "AdapterValidationIssue",
    "AdapterValidationReport",
    "validate_payoff_adapter",
    "validate_external_config_payload",
)
