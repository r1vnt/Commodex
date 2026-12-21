"""Validation utilities for payoff adapters and external configuration payloads."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from ..exceptions import UntrustedImplementationError
from ..protocols import PayoffDefinitionProvider
from .base import check_external_payload_security

__all__ = (
    "AdapterValidationIssue",
    "AdapterValidationReport",
    "validate_payoff_adapter",
    "validate_external_config_payload",
)


@dataclass(frozen=True, slots=True)
class AdapterValidationIssue:
    code: str
    message: str
    severity: str = "ERROR"


@dataclass(frozen=True, slots=True)
class AdapterValidationReport:
    is_valid: bool
    issues: tuple[AdapterValidationIssue, ...] = ()


def validate_payoff_adapter(adapter: Any) -> AdapterValidationReport:
    """Verify protocol conformance and non-empty provider_id on an external payoff adapter."""
    issues: list[AdapterValidationIssue] = []
    if not isinstance(adapter, PayoffDefinitionProvider):
        issues.append(
            AdapterValidationIssue(
                "PROTOCOL_VIOLATION",
                f"{type(adapter).__name__} does not satisfy PayoffDefinitionProvider protocol",
            )
        )
    else:
        pid = getattr(adapter, "provider_id", None)
        if not isinstance(pid, str) or not pid.strip():
            issues.append(AdapterValidationIssue("INVALID_PROVIDER_ID", "provider_id must be a non-empty string"))
    return AdapterValidationReport(
        is_valid=not any(i.severity == "ERROR" for i in issues),
        issues=tuple(issues),
    )


def validate_external_config_payload(
    payload: Mapping[str, Any],
    *,
    allowlisted_implementations: Iterable[str] | None = None,
) -> AdapterValidationReport:
    """Validate an external config/JSON payoff payload against security allowlist rules."""
    issues: list[AdapterValidationIssue] = []
    if not isinstance(payload, Mapping):
        return AdapterValidationReport(
            is_valid=False,
            issues=(AdapterValidationIssue("NOT_A_MAPPING", f"Expected Mapping, got {type(payload).__name__}"),),
        )
    if "payoff_id" not in payload:
        issues.append(AdapterValidationIssue("MISSING_PAYOFF_ID", "External payload missing required 'payoff_id'"))
    allowlist = None if allowlisted_implementations is None else frozenset(allowlisted_implementations)
    try:
        check_external_payload_security(payload, allowlisted_implementations=allowlist)
    except UntrustedImplementationError as exc:
        issues.append(AdapterValidationIssue("UNTRUSTED_PAYLOAD", str(exc)))
    return AdapterValidationReport(
        is_valid=not any(i.severity == "ERROR" for i in issues),
        issues=tuple(issues),
    )
