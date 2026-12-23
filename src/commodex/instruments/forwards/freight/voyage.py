"""Forward voyage charter commitments (section 19.2).

A forward voyage charter commits a vessel to carry a cargo between agreed
ports in a future loading period (laycan), at a rate per tonne or a lump
sum. This module records the commercial commitment and checks loading,
quantity and destination against it. Full charter-party terms, laytime and
demurrage calculations and voyage events belong to the dedicated Freight
package; ``charter_party_reference`` and ``demurrage_reference`` point there.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ...cashflows.money import Money, _exact_decimal
from ...specifications.identifiers import _text
from ..commodity import fraction, is_mass, references
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .route import FreightRoute, VesselClass

__all__ = ["ForwardVoyageCharter", "ToleranceOption", "VoyageFreight"]


class ToleranceOption(StrEnum):
    OWNER = "owner"
    CHARTERER = "charterer"


@dataclass(frozen=True, slots=True)
class VoyageFreight:
    freight: Money
    dead_freight: Money
    problems: tuple[str, ...]

    @property
    def total(self) -> Money:
        return Money(amount=self.freight.amount + self.dead_freight.amount, currency=self.freight.currency)


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardVoyageCharter:
    """A future voyage: cargo, ports, laycan and freight terms.

    Give ``rate_per_tonne`` or ``lump_sum``. The cargo may vary by
    ``tolerance`` (more or less, at ``tolerance_option``'s choice); short
    loading below the band incurs dead freight at the voyage rate. Cargo
    loaded above the band is flagged; freight is paid on it unless
    ``freight_on_overage`` is False, in which case freight stops at the
    maximum.
    """

    charter_id: str
    vessel_class: VesselClass
    load_ports: tuple[str, ...]
    discharge_ports: tuple[str, ...]
    laycan_start: date
    laycan_end: date
    cargo: QuantityAmount
    currency: str
    rate_per_tonne: Decimal | None = None
    lump_sum: Decimal | None = None
    tolerance: Decimal = Decimal(0)
    tolerance_option: ToleranceOption = ToleranceOption.OWNER
    freight_on_overage: bool = True
    route: FreightRoute | None = None
    excluded_destinations: tuple[str, ...] = ()
    charter_party_reference: str | None = None
    demurrage_reference: str | None = None
    cargo_contract_reference: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "charter_id", _text(self.charter_id, "charter_id"))
        if not isinstance(self.vessel_class, VesselClass):
            raise ForwardValidationError("Expected a vessel class")
        for name in ("load_ports", "discharge_ports"):
            ports = references(getattr(self, name), name)
            if not ports:
                raise ForwardValidationError(f"Name the {name.replace('_', ' ')}")
            object.__setattr__(self, name, ports)
        object.__setattr__(self, "excluded_destinations", references(self.excluded_destinations, "destination"))
        if overlap := set(self.discharge_ports) & set(self.excluded_destinations):
            raise ForwardValidationError(f"Discharge ports are excluded destinations: {sorted(overlap)}")
        if not isinstance(self.laycan_start, date) or not isinstance(self.laycan_end, date) \
                or self.laycan_end < self.laycan_start:
            raise ForwardValidationError("A laycan needs dates with end on or after start")
        if not isinstance(self.cargo, QuantityAmount) or self.cargo.magnitude <= 0 or not is_mass(self.cargo.unit):
            raise ForwardValidationError("The cargo is a positive mass")
        object.__setattr__(self, "currency", _text(self.currency, "currency"))
        if (self.rate_per_tonne is None) == (self.lump_sum is None):
            raise ForwardValidationError("Give a rate per tonne or a lump sum")
        for name in ("rate_per_tonne", "lump_sum"):
            if getattr(self, name) is not None:
                value = _exact_decimal(getattr(self, name), name)
                if value < 0:
                    raise ForwardValidationError(f"{name} cannot be negative")
                object.__setattr__(self, name, value)
        object.__setattr__(self, "tolerance", fraction(self.tolerance, "cargo tolerance"))
        object.__setattr__(self, "tolerance_option", ToleranceOption(self.tolerance_option))
        if self.route is not None and not isinstance(self.route, FreightRoute):
            raise ForwardValidationError("Expected a freight route")
        for name in ("charter_party_reference", "demurrage_reference", "cargo_contract_reference"):
            if getattr(self, name) is not None:
                object.__setattr__(self, name, _text(getattr(self, name), name))

    def cargo_band(self) -> tuple[QuantityAmount, QuantityAmount]:
        return self.cargo.scaled(1 - self.tolerance), self.cargo.scaled(1 + self.tolerance)

    def loading_problems(self, *, loaded_on: date, load_port: str) -> tuple[str, ...]:
        found = []
        if not self.laycan_start <= loaded_on <= self.laycan_end:
            found.append(f"loading on {loaded_on} is outside the laycan {self.laycan_start} to {self.laycan_end}")
        if load_port not in self.load_ports:
            found.append(f"{load_port} is not an agreed load port")
        return tuple(found)

    def destination_problem(self, port: str) -> str | None:
        if port in self.excluded_destinations:
            return f"{port} is an excluded destination"
        if port not in self.discharge_ports:
            return f"{port} is not an agreed discharge port"
        return None

    def freight(self, loaded: QuantityAmount) -> VoyageFreight:
        """Freight on the loaded cargo, plus dead freight for any shortfall below the band."""
        low, high = self.cargo_band()
        tonnes = loaded.to("tonne").exact
        problems = []
        if tonnes > high.to("tonne").exact:
            problems.append(f"loaded {loaded.magnitude} {loaded.unit} exceeds the maximum {high.magnitude} {high.unit}")
        if self.lump_sum is not None:
            return VoyageFreight(Money(amount=self.lump_sum, currency=self.currency),
                                 Money(amount=Decimal(0), currency=self.currency), tuple(problems))
        rate = self.rate_per_tonne
        short = max(low.to("tonne").exact - tonnes, 0)
        payable = tonnes if self.freight_on_overage else min(tonnes, high.to("tonne").exact)
        freight = QuantityAmount.from_fraction(payable, "tonne").magnitude * rate
        dead = QuantityAmount.from_fraction(short, "tonne").magnitude * rate
        if short:
            problems.append(f"short-loaded by {QuantityAmount.from_fraction(short, 'tonne').magnitude} tonne")
        return VoyageFreight(Money(amount=freight, currency=self.currency), Money(amount=dead, currency=self.currency),
                             tuple(problems))
