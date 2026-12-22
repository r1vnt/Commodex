"""Future certificate or allowance transfers between registry accounts.

Eligibility (unit type, vintage, registry) is checked against the terms
before the transfer is recorded as a shared lifecycle registry entitlement
transfer.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ....core.conventions.delivery import PhysicalDeliveryMechanism
from ...lifecycle.delivery import EntitlementTransferKind, record_entitlement_transfer
from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .physical import ForwardDelivery, ForwardDeliveryObligation
from .windows import DeliveryWindow

__all__ = ["RegistryTerms", "RegistryUnits", "record_registry_transfer", "registry_obligation"]


@dataclass(frozen=True, slots=True)
class RegistryTerms:
    registry_id: str
    from_account: str
    to_account: str
    eligible_unit_types: frozenset[str]
    eligible_vintages: frozenset[int] | None = None

    def __post_init__(self):
        for name in ("registry_id", "from_account", "to_account"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        object.__setattr__(self, "eligible_unit_types", frozenset(self.eligible_unit_types))
        if not self.eligible_unit_types:
            raise ForwardValidationError("Name at least one eligible unit type")
        if self.eligible_vintages is not None:
            object.__setattr__(self, "eligible_vintages", frozenset(self.eligible_vintages))


@dataclass(frozen=True, slots=True)
class RegistryUnits:
    """The units actually transferred: their type, vintage and accounts."""

    unit_type: str
    vintage: int | None
    from_account: str
    to_account: str


def _violation(terms: RegistryTerms, units: RegistryUnits) -> str | None:
    if units.unit_type not in terms.eligible_unit_types:
        return f"{units.unit_type} units are not eligible"
    if terms.eligible_vintages is not None and units.vintage not in terms.eligible_vintages:
        return f"vintage {units.vintage} is not eligible"
    if (units.from_account, units.to_account) != (terms.from_account, terms.to_account):
        return "the transfer is not between the contractual accounts"
    return None


def registry_obligation(obligation_id: str, instrument_id: str, quantity: QuantityAmount, window: DeliveryWindow,
                        terms: RegistryTerms, **obligation_terms) -> ForwardDeliveryObligation:
    return ForwardDeliveryObligation(obligation_id, instrument_id, quantity, window, terms.registry_id,
                                     mechanism=PhysicalDeliveryMechanism.REGISTRY_TRANSFER, mode="entitlement",
                                     **obligation_terms)


def record_registry_transfer(delivery: ForwardDelivery, terms: RegistryTerms, units: RegistryUnits, *,
                             delivery_id: str, transfer_reference: str, quantity: QuantityAmount,
                             transferred_at: datetime, source_id: str) -> ForwardDelivery:
    reason = _violation(terms, units)
    if reason:
        raise ForwardValidationError(f"Ineligible registry transfer: {reason}")
    if not delivery.obligation.window.contains(transferred_at):
        raise ForwardValidationError("The transfer falls outside the delivery window")
    quantity = quantity.to(delivery.obligation.quantity.unit)
    return delivery.applied(record_entitlement_transfer(
        delivery.state, delivery_id=delivery_id, transfer_kind=EntitlementTransferKind.REGISTRY_TRANSFER,
        quantity=quantity.magnitude, quantity_unit=quantity.unit, registry_or_custodian=terms.registry_id,
        entitlement_reference=transfer_reference, transferred_at=transferred_at, source_id=source_id))
