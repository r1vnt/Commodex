"""Validation rules for declarative contractual commercial term specifications."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .capacity_rights import CapacityRightsSpecification
from .delivery_terms import ContractualDeliveryTerms
from .disruption import DisruptionPolicySpecification
from .documentation import DocumentaryRequirementsSpecification
from .location_optionality import LocationOptionalitySpecification
from .make_up_rights import MakeUpRightsSpecification
from .payment_terms import ContractualPaymentTerms
from .quality_optionality import QualityOptionalitySpecification
from .quantity_optionality import QuantityOptionalitySpecification
from .storage_rights import StorageRightsSpecification
from .swing import SwingRightsSpecification
from .take_or_pay import TakeOrPaySpecification
from .termination import TerminationSpecification

if TYPE_CHECKING:
    from .types import ContractualSpecification

__all__ = [
    "validate_contractual_specification",
]


def validate_contractual_specification(spec: ContractualSpecification) -> None:
    """Validate component types and cross-term commercial consistency."""
    for value, kind in (
        (spec.delivery_terms, ContractualDeliveryTerms),
        (spec.payment_terms, ContractualPaymentTerms),
        (spec.quantity_optionality, QuantityOptionalitySpecification),
        (spec.quality_optionality, QualityOptionalitySpecification),
        (spec.location_optionality, LocationOptionalitySpecification),
        (spec.take_or_pay, TakeOrPaySpecification),
        (spec.make_up_rights, MakeUpRightsSpecification),
        (spec.swing, SwingRightsSpecification),
        (spec.storage_rights, StorageRightsSpecification),
        (spec.capacity_rights, CapacityRightsSpecification),
        (spec.termination, TerminationSpecification),
        (spec.disruption, DisruptionPolicySpecification),
        (spec.documentation, DocumentaryRequirementsSpecification),
    ):
        if value is not None and not isinstance(value, kind):
            raise TypeError(f"Expected {kind.__name__}, got {type(value).__name__}")

    # Location consistency between delivery_terms and location_optionality
    if spec.delivery_terms is not None and spec.location_optionality is not None:
        if spec.delivery_terms.location_id != spec.location_optionality.primary_location_id:
            raise ValueError(
                f"delivery_terms location ({spec.delivery_terms.location_id!r}) conflicts with "
                f"location_optionality.primary_location_id ({spec.location_optionality.primary_location_id!r})"
            )

    # Take-or-pay and quantity optionality consistency when both share a unit
    if spec.take_or_pay is not None and spec.quantity_optionality is not None:
        top = spec.take_or_pay
        qopt = spec.quantity_optionality
        if top.quantity_unit == qopt.quantity_unit:
            if (
                top.minimum_annual_quantity is not None
                and qopt.max_annual_quantity is not None
                and top.minimum_annual_quantity > qopt.max_annual_quantity
            ):
                raise ValueError(
                    "take_or_pay.minimum_annual_quantity cannot exceed quantity_optionality.max_annual_quantity"
                )

    # Swing and take-or-pay consistency when both share a unit
    if spec.swing is not None and spec.take_or_pay is not None:
        if spec.swing.quantity_unit == spec.take_or_pay.quantity_unit:
            if (
                spec.take_or_pay.minimum_annual_quantity is not None
                and spec.swing.max_total_quantity is not None
                and spec.take_or_pay.minimum_annual_quantity > spec.swing.max_total_quantity
            ):
                raise ValueError(
                    "take_or_pay.minimum_annual_quantity cannot exceed swing.max_total_quantity"
                )

    # Make-up rights unit alignment with take-or-pay when both specified
    if spec.make_up_rights is not None and spec.take_or_pay is not None:
        if (
            spec.make_up_rights.quantity_unit is not None
            and spec.make_up_rights.quantity_unit != spec.take_or_pay.quantity_unit
        ):
            raise ValueError(
                f"make_up_rights.quantity_unit ({spec.make_up_rights.quantity_unit!r}) conflicts with "
                f"take_or_pay.quantity_unit ({spec.take_or_pay.quantity_unit!r})"
            )
