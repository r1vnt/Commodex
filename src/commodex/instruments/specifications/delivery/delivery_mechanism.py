"""Instrument terms use Core mechanisms, including Core's custom discharge mode."""

from ....core.conventions.delivery import (
    DeliveryMechanismConvention, PhysicalDeliveryMechanism, PhysicalDischargeMode,
)


def service_provision(**parameters) -> DeliveryMechanismConvention:
    """Select a named service without assuming a physical transfer of material."""
    return DeliveryMechanismConvention(
        PhysicalDeliveryMechanism.CUSTOM_MECHANISM, custom_name="service_provision",
        parameters=parameters,
    )


__all__ = [
    "DeliveryMechanismConvention", "PhysicalDeliveryMechanism", "PhysicalDischargeMode",
    "service_provision",
]
