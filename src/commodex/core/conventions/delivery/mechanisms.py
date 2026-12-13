"""Delivery mechanism conventions describing how commodity entitlement is transferred."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import cast

from ...calendar.provenance import freeze_audit_value
from ..settlement.physical import PhysicalDeliveryMechanism, PhysicalDischargeMode

__all__ = [
    "DeliveryMechanismConvention",
    "PhysicalDeliveryMechanism",
    "PhysicalDischargeMode",
]


def _opt_text(value: object, name: str) -> str | None:
    if value is None:
        return None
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
class DeliveryMechanismConvention:
    """Contractual specification of how commodity material or entitlement is transferred."""

    mechanism: PhysicalDeliveryMechanism | str
    custom_name: str | None = None
    operator_or_custodian: str | None = None
    description: str = ""
    parameters: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        mech = PhysicalDeliveryMechanism(self.mechanism)
        object.__setattr__(self, "mechanism", mech)
        custom = _opt_text(self.custom_name, "custom_name")
        if custom is not None and mech is not PhysicalDeliveryMechanism.CUSTOM_MECHANISM:
            raise ValueError("custom_name is only permitted when mechanism='custom_mechanism'")
        object.__setattr__(self, "custom_name", custom)
        object.__setattr__(
            self,
            "operator_or_custodian",
            _opt_text(self.operator_or_custodian, "operator_or_custodian"),
        )
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")
        object.__setattr__(self, "parameters", _freeze(self.parameters))

    @property
    def discharge_mode(self) -> PhysicalDischargeMode:
        return cast(PhysicalDeliveryMechanism, self.mechanism).discharge_mode

    @property
    def involves_material_transport(self) -> bool:
        return cast(PhysicalDeliveryMechanism, self.mechanism).involves_material_transport
