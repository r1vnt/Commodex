"""Contractual risk-of-loss transfer conventions."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import cast

from ...calendar.provenance import freeze_audit_value
from .enums import PartyRole, RiskTransferTrigger

__all__ = ["RiskTransferConvention"]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class RiskTransferConvention:
    """Explicit contractual specification of when and where risk of loss transfers."""

    trigger: RiskTransferTrigger | str
    transfer_point: str
    insurance_party: PartyRole | str | None = None
    description: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "trigger", RiskTransferTrigger(self.trigger))
        object.__setattr__(self, "transfer_point", _text(self.transfer_point, "transfer_point"))
        if self.insurance_party is not None:
            object.__setattr__(self, "insurance_party", PartyRole(self.insurance_party))
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "parameters", _freeze(self.parameters))
