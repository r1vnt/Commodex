"""Contractual ownership (title) transfer conventions independent of Incoterms."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import cast

from ...calendar.provenance import freeze_audit_value
from .enums import TitleTransferTrigger

__all__ = ["TitleTransferConvention"]


def _text(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{name} cannot be blank")
    return cleaned


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _text(value, name)


def _freeze(data: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(data, Mapping):
        raise TypeError("Expected a mapping")
    return cast(Mapping[str, object], freeze_audit_value(data))


@dataclass(frozen=True, slots=True)
class TitleTransferConvention:
    """Explicit contractual specification of when and where legal title passes."""

    trigger: TitleTransferTrigger | str
    transfer_point: str
    requires_payment: bool = False
    registry_or_custodian: str | None = None
    document_trigger: str | None = None
    description: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "trigger", TitleTransferTrigger(self.trigger))
        object.__setattr__(self, "transfer_point", _text(self.transfer_point, "transfer_point"))
        if type(self.requires_payment) is not bool:
            raise TypeError("requires_payment must be a bool")
        object.__setattr__(
            self,
            "registry_or_custodian",
            _opt_text(self.registry_or_custodian, "registry_or_custodian"),
        )
        object.__setattr__(
            self, "document_trigger", _opt_text(self.document_trigger, "document_trigger")
        )
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "parameters", _freeze(self.parameters))
