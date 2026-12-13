"""Validation for physical delivery conventions, Incoterms, and transfer rules."""

from __future__ import annotations

from ..settlement.physical import PhysicalDeliveryMechanism
from .enums import IncotermTransportMode
from .types import DeliveryConvention

__all__ = [
    "DeliveryValidationError",
    "validate_delivery_convention",
]

_NON_MARITIME_MECHANISMS = frozenset(
    {
        PhysicalDeliveryMechanism.PIPELINE_DELIVERY,
        PhysicalDeliveryMechanism.GRID_DELIVERY,
        PhysicalDeliveryMechanism.TRUCK_DELIVERY,
        PhysicalDeliveryMechanism.RAIL_DELIVERY,
        PhysicalDeliveryMechanism.REGISTRY_TRANSFER,
        PhysicalDeliveryMechanism.VAULT_OR_ACCOUNT_TRANSFER,
    }
)


class DeliveryValidationError(ValueError):
    """Structured validation error for physical delivery conventions."""

    def __init__(self, category: str, message: str):
        self.category = category
        super().__init__(f"{category}: {message}")


def validate_delivery_convention(
    convention: DeliveryConvention,
    *,
    require_explicit_title_transfer: bool = False,
) -> None:
    """Validate structural, transport-mode, and title-transfer consistency on a delivery convention."""
    if not isinstance(convention, DeliveryConvention):
        raise DeliveryValidationError("structural", "Expected a DeliveryConvention")

    if require_explicit_title_transfer and convention.title_transfer is None:
        raise DeliveryValidationError(
            "title_transfer",
            "Title transfer must be explicitly specified and cannot be inferred from an Incoterm",
        )

    if convention.incoterm is not None:
        if (
            convention.incoterm.transport_mode is IncotermTransportMode.SEA_AND_INLAND_WATERWAY
            and convention.mechanism.mechanism in _NON_MARITIME_MECHANISMS
        ):
            raise DeliveryValidationError(
                "incoterm",
                f"Sea/inland-waterway Incoterm {convention.incoterm.term.value!r} is incompatible "
                f"with delivery mechanism {convention.mechanism.mechanism.value!r}",
            )
