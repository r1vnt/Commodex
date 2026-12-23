"""Industrial gas forwards: scheduled gas supply and capacity-linked delivery.

Pipeline and on-site supply reserve capacity (a delivery rate) and are
usually billed as a fixed facility charge, a capacity charge on the reserved
rate and a usage charge at the contract price. :meth:`monthly_statement`
splits a period's bill that way and reports usage beyond what the reserved
capacity could deliver, which the contract may price separately.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ...cashflows.money import Money, _exact_decimal
from ...spot.industrial.industrial_gases import IndustrialGas
from ..commodity import fraction, is_mass, is_volume
from ..exceptions import ForwardValidationError, MissingForwardInputError
from ..quantities.fixed import QuantityAmount
from .common import CapacityRequirement, IndustrialForward

__all__ = ["GasSupplyCharges", "GasSupplyMode", "GasSupplyStatement", "IndustrialGas", "IndustrialGasForward"]


class GasSupplyMode(StrEnum):
    PIPELINE = "pipeline"
    ON_SITE = "on_site"
    BULK_LIQUID = "bulk_liquid"
    CYLINDER = "cylinder"


_CAPACITY_LINKED = frozenset({GasSupplyMode.PIPELINE, GasSupplyMode.ON_SITE})


@dataclass(frozen=True, slots=True, kw_only=True)
class GasSupplyCharges:
    """Per-period charges in the contract currency; ``capacity_rate`` is per unit of reserved rate."""

    facility_charge: Decimal = Decimal(0)
    capacity_rate: Decimal = Decimal(0)
    excess_price: Decimal | None = None

    def __post_init__(self):
        for name in ("facility_charge", "capacity_rate", "excess_price"):
            value = getattr(self, name)
            if value is None:
                continue
            value = _exact_decimal(value, name)
            if value < 0:
                raise ForwardValidationError(f"{name} cannot be negative")
            object.__setattr__(self, name, value)


@dataclass(frozen=True, slots=True)
class GasSupplyStatement:
    facility: Money
    capacity: Money
    usage: Money
    excess_quantity: QuantityAmount
    excess: Money

    @property
    def total(self) -> Money:
        amount = self.facility.amount + self.capacity.amount + self.usage.amount + self.excess.amount
        return Money(amount=amount, currency=self.usage.currency)


@dataclass(frozen=True, slots=True, kw_only=True)
class IndustrialGasForward(IndustrialForward):
    gas: IndustrialGas
    mode: GasSupplyMode
    minimum_purity: Decimal | None = None
    charges: GasSupplyCharges | None = None

    def __post_init__(self):
        IndustrialForward.__post_init__(self)
        object.__setattr__(self, "gas", IndustrialGas(self.gas))
        object.__setattr__(self, "mode", GasSupplyMode(self.mode))
        if self.minimum_purity is not None:
            object.__setattr__(self, "minimum_purity", fraction(self.minimum_purity, "minimum purity"))
        self.require_quantity_unit(lambda u: is_mass(u) or is_volume(u), "a mass or volume")
        if self.mode in _CAPACITY_LINKED:
            self.require_physical(f"{self.mode.value} supply")
            if not self.capacity:
                raise ForwardValidationError(f"{self.mode.value} supply needs a capacity requirement")
        if self.charges is not None and not isinstance(self.charges, GasSupplyCharges):
            raise ForwardValidationError("Expected gas supply charges")
        if self.charges and self.charges.capacity_rate and not self.capacity:
            raise ForwardValidationError("A capacity charge needs reserved capacity")

    def reserved(self, period_start) -> CapacityRequirement | None:
        return next((c for c in self.capacity if c.start <= period_start < c.end), None)

    def monthly_statement(self, *, usage: QuantityAmount, unit_price, period_start, period_end) -> GasSupplyStatement:
        """Facility, capacity, usage and excess charges for usage between the two dates."""
        if self.charges is None:
            raise MissingForwardInputError("The contract has no supply charges")
        if period_end <= period_start:
            raise ForwardValidationError("A billing period needs an end after its start")
        currency = self.instrument.pricing_terms.currency
        price = _exact_decimal(unit_price, "unit price")
        reserved = self.reserved(period_start)
        capacity_charge = Decimal(0)
        excess = QuantityAmount.zero(usage.unit)
        if reserved is not None:
            capacity_charge = self.charges.capacity_rate * reserved.capacity.magnitude
            limit = reserved.capacity.over(period_end - period_start).to(usage.unit)
            if usage.exact > limit.exact:
                excess = usage - limit
        if not excess.is_zero() and self.charges.excess_price is None:
            excess_money, billed = Decimal(0), usage
        else:
            excess_money = excess.magnitude * (self.charges.excess_price or Decimal(0))
            billed = usage - excess
        return GasSupplyStatement(
            facility=Money(amount=self.charges.facility_charge, currency=currency),
            capacity=Money(amount=capacity_charge, currency=currency),
            usage=Money(amount=billed.magnitude * price, currency=currency),
            excess_quantity=excess,
            excess=Money(amount=excess_money, currency=currency),
        )
