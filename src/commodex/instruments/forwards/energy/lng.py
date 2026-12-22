"""LNG cargo forwards: cargo capacity, measured mass, boil-off and payable energy.

An :class:`LNGCargoForward` is one future cargo, delivered FOB (title at
the loading port, priced on the loading month) or DES (title at the
discharge terminal, priced on the delivery month). Cargo windows,
destinations and notices come from forward :class:`CargoTerms`; prices from
the pricing layer: fixed, benchmark-linked, oil-linked
(:func:`.indexation.oil_indexed_price`) or hybrid
(:func:`.indexation.hybrid_price`).

Four quantities are kept apart and never stand in for one another
(:class:`LNGQuantities`):

* **contracted capacity**: the cargo's agreed size as a liquid volume;
* **loaded mass** and **discharged mass**: measured at each handover;
* **payable energy**: the measured mass at the payable handover times the
  measured heating value.

Boil-off is the measured loss between loading and discharge. A
:class:`BoilOffAllowance` states how much is permitted per voyage day and
who bears any excess. Provisional and final invoices
(:class:`LNGCargoInvoice`) bill estimated and then measured energy, the
final invoice settling only the balance.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ...cashflows.money import Money, _exact_decimal
from ...specifications.identifiers import _text
from ..delivery.cargo import CargoTerms
from ..exceptions import ForwardValidationError, MissingForwardInputError
from ..flexibility.destination import (
    DestinationFlexibility,
    destination_flexibility_from_cargo,
)
from ..quantities.fixed import QuantityAmount
from .common import (
    EnergyForward,
    HeatingValue,
    energy_of,
    is_energy,
    is_mass,
    is_volume,
)

__all__ = [
    "BoilOffAllowance",
    "BoilOffAssessment",
    "LNGCargoForward",
    "LNGCargoInvoice",
    "LNGCargoProgramme",
    "LNGDeliveryBasis",
    "LNGInvoiceKind",
    "LNGQuantities",
    "TerminalRestriction",
]


class LNGDeliveryBasis(StrEnum):
    FOB = "fob"
    DES = "des"


@dataclass(frozen=True, slots=True, kw_only=True)
class LNGQuantities:
    """The distinct quantities of one cargo, as supplied so far."""

    cargo_id: str
    contracted_capacity: QuantityAmount
    loaded_mass: QuantityAmount | None = None
    discharged_mass: QuantityAmount | None = None
    payable_energy: QuantityAmount | None = None

    def __post_init__(self):
        object.__setattr__(self, "cargo_id", _text(self.cargo_id, "cargo"))
        if not isinstance(self.contracted_capacity, QuantityAmount) or not is_volume(self.contracted_capacity.unit):
            raise ForwardValidationError("Contracted cargo capacity is a liquid volume")
        for name in ("loaded_mass", "discharged_mass"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, QuantityAmount) or not is_mass(value.unit)):
                raise ForwardValidationError(f"{name.replace('_', ' ')} must be a mass")
        if self.payable_energy is not None and (
                not isinstance(self.payable_energy, QuantityAmount) or not is_energy(self.payable_energy.unit)):
            raise ForwardValidationError("Payable energy must be an energy quantity")
        boil_off = self.boil_off
        if boil_off is not None and boil_off.magnitude < 0:
            raise ForwardValidationError("Discharged mass cannot exceed loaded mass")

    @property
    def boil_off(self) -> QuantityAmount | None:
        """Measured loss between the handovers, or None until both are measured."""
        if self.loaded_mass is None or self.discharged_mass is None:
            return None
        return self.loaded_mass - self.discharged_mass.to(self.loaded_mass.unit)


@dataclass(frozen=True, slots=True, kw_only=True)
class BoilOffAssessment:
    actual: QuantityAmount
    allowed: QuantityAmount
    excess: QuantityAmount
    excess_for_account_of: str


@dataclass(frozen=True, slots=True, kw_only=True)
class BoilOffAllowance:
    """Permitted boil-off as a fraction of loaded mass per voyage day, e.g. 0.0015 (0.15%)."""

    daily_rate: Decimal
    excess_for_account_of: str
    reference: str

    def __post_init__(self):
        object.__setattr__(self, "daily_rate", _exact_decimal(self.daily_rate, "boil-off rate"))
        if not 0 < self.daily_rate < 1:
            raise ForwardValidationError("A boil-off rate is a fraction between 0 and 1")
        object.__setattr__(self, "excess_for_account_of", _text(self.excess_for_account_of, "party"))
        object.__setattr__(self, "reference", _text(self.reference, "boil-off reference"))

    def allowed(self, loaded_mass: QuantityAmount, voyage_days) -> QuantityAmount:
        days = _exact_decimal(voyage_days, "voyage days")
        if days < 0:
            raise ForwardValidationError("Voyage days cannot be negative")
        return loaded_mass.scaled(self.daily_rate * days)

    def assess(self, quantities: LNGQuantities, voyage_days) -> BoilOffAssessment:
        actual = quantities.boil_off
        if actual is None:
            raise MissingForwardInputError("Boil-off needs both loaded and discharged mass")
        allowed = self.allowed(quantities.loaded_mass, voyage_days)
        excess = actual - allowed
        if excess.magnitude < 0:
            excess = QuantityAmount.zero(actual.unit)
        return BoilOffAssessment(actual=actual, allowed=allowed, excess=excess,
                                 excess_for_account_of=self.excess_for_account_of)


@dataclass(frozen=True, slots=True, kw_only=True)
class TerminalRestriction:
    """What a terminal accepts. ``approved_vessels`` of None means any vessel."""

    terminal_id: str
    maximum_capacity: QuantityAmount | None = None
    minimum_capacity: QuantityAmount | None = None
    approved_vessels: frozenset[str] | None = None
    excluded: bool = False

    def __post_init__(self):
        object.__setattr__(self, "terminal_id", _text(self.terminal_id, "terminal"))
        for name in ("maximum_capacity", "minimum_capacity"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, QuantityAmount) or not is_volume(value.unit)):
                raise ForwardValidationError("Terminal capacity limits are liquid volumes")
        if self.approved_vessels is not None:
            object.__setattr__(self, "approved_vessels", frozenset(self.approved_vessels))

    def problems(self, capacity: QuantityAmount, vessel: str | None = None) -> tuple[str, ...]:
        found = []
        if self.excluded:
            found.append(f"terminal {self.terminal_id} is excluded")
        size = capacity.magnitude
        if self.maximum_capacity is not None and size > self.maximum_capacity.to(capacity.unit).magnitude:
            found.append(f"cargo exceeds the {self.terminal_id} maximum")
        if self.minimum_capacity is not None and size < self.minimum_capacity.to(capacity.unit).magnitude:
            found.append(f"cargo is below the {self.terminal_id} minimum")
        if self.approved_vessels is not None:
            if vessel is None:
                found.append(f"{self.terminal_id} requires an approved vessel to be named")
            elif vessel not in self.approved_vessels:
                found.append(f"vessel {vessel} is not approved at {self.terminal_id}")
        return tuple(found)


class LNGInvoiceKind(StrEnum):
    PROVISIONAL = "provisional"
    FINAL = "final"


@dataclass(frozen=True, slots=True, kw_only=True)
class LNGCargoInvoice:
    """One cargo invoice. A final invoice's ``amount_due`` is its balance against the provisional one."""

    kind: LNGInvoiceKind
    cargo_id: str
    energy: QuantityAmount
    unit_price: Decimal
    amount: Money
    amount_due: Money
    supersedes: LNGCargoInvoice | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class LNGCargoForward(EnergyForward):
    cargo: CargoTerms
    basis: LNGDeliveryBasis
    contracted_capacity: QuantityAmount
    boil_off: BoilOffAllowance | None = None
    terminals: tuple[TerminalRestriction, ...] = ()
    payable_stage: str | None = None

    def __post_init__(self):
        EnergyForward.__post_init__(self)
        object.__setattr__(self, "basis", LNGDeliveryBasis(self.basis))
        object.__setattr__(self, "terminals", tuple(self.terminals))
        self.require_physical("An LNG cargo")
        if not isinstance(self.cargo, CargoTerms) or self.cargo.instrument_id != self.instrument.instrument_id:
            raise ForwardValidationError("Expected this forward's cargo terms")
        if not isinstance(self.contracted_capacity, QuantityAmount) or not is_volume(self.contracted_capacity.unit):
            raise ForwardValidationError("Contracted cargo capacity is a liquid volume")
        if self.boil_off is not None and not isinstance(self.boil_off, BoilOffAllowance):
            raise ForwardValidationError("Expected a boil-off allowance")
        if any(not isinstance(t, TerminalRestriction) for t in self.terminals):
            raise ForwardValidationError("Expected terminal restrictions")
        stage = self.payable_stage or ("loaded" if self.basis is LNGDeliveryBasis.FOB else "discharged")
        if stage not in ("loaded", "discharged"):
            raise ForwardValidationError("Payable energy is measured at loading or discharge")
        object.__setattr__(self, "payable_stage", stage)
        self.require_price_basis("MJ")
        self.require_quantity_unit(is_energy, "an energy quantity")

    @property
    def contract_month(self):
        """The loading month for FOB, the delivery month for DES."""
        return self.cargo.delivery_month

    def quantities(self, **measured) -> LNGQuantities:
        return LNGQuantities(cargo_id=self.cargo.cargo_id, contracted_capacity=self.contracted_capacity, **measured)

    def payable_energy(self, quantities: LNGQuantities, heating_value: HeatingValue, *,
                       target_unit: str = "MMBtu") -> LNGQuantities:
        """``quantities`` with payable energy from the payable handover's mass."""
        if quantities.cargo_id != self.cargo.cargo_id:
            raise ForwardValidationError("Quantities belong to a different cargo")
        mass = quantities.loaded_mass if self.payable_stage == "loaded" else quantities.discharged_mass
        if mass is None:
            raise MissingForwardInputError(f"No {self.payable_stage} mass measured")
        energy = energy_of(mass, heating_value, target_unit=target_unit)
        return LNGQuantities(cargo_id=quantities.cargo_id, contracted_capacity=quantities.contracted_capacity,
                             loaded_mass=quantities.loaded_mass, discharged_mass=quantities.discharged_mass,
                             payable_energy=energy)

    def assess_boil_off(self, quantities: LNGQuantities, voyage_days) -> BoilOffAssessment:
        if self.boil_off is None:
            raise ForwardValidationError("No contractual boil-off allowance")
        return self.boil_off.assess(quantities, voyage_days)

    def terminal_problems(self, terminal_id: str, *, vessel: str | None = None) -> tuple[str, ...]:
        """Why this cargo cannot discharge (or load) at ``terminal_id``; empty when it can."""
        restriction = next((t for t in self.terminals if t.terminal_id == terminal_id), None)
        found = list(restriction.problems(self.contracted_capacity, vessel) if restriction else ())
        problem = self.cargo.destinations.violation(terminal_id)
        if problem:
            found.append(problem)
        return tuple(found)

    def destination_right(self, holder: str, **options) -> DestinationFlexibility:
        """The cargo's destination election right for ``holder``, from its cargo terms."""
        return destination_flexibility_from_cargo(self.cargo, holder=holder, **options)

    # -- invoices -------------------------------------------------------------

    def _amount(self, energy: QuantityAmount, unit_price) -> tuple[Decimal, Money]:
        terms = self.instrument.pricing_terms
        price = _exact_decimal(unit_price, "unit price")
        denominator = terms.quotation_unit.split("/", 1)[1]
        billed = energy.to(denominator)
        return price, Money(amount=billed.magnitude * price, currency=terms.currency)

    def provisional_invoice(self, estimated_energy: QuantityAmount, provisional_price) -> LNGCargoInvoice:
        price, amount = self._amount(estimated_energy, provisional_price)
        return LNGCargoInvoice(kind=LNGInvoiceKind.PROVISIONAL, cargo_id=self.cargo.cargo_id,
                               energy=estimated_energy, unit_price=price, amount=amount, amount_due=amount)

    def final_invoice(self, quantities: LNGQuantities, final_price, *,
                      provisional: LNGCargoInvoice | None = None) -> LNGCargoInvoice:
        """Bill measured payable energy; with a provisional invoice, only the balance is due."""
        if quantities.payable_energy is None:
            raise MissingForwardInputError("Final invoicing needs the measured payable energy")
        if provisional is not None and (provisional.kind is not LNGInvoiceKind.PROVISIONAL
                                        or provisional.cargo_id != self.cargo.cargo_id):
            raise ForwardValidationError("Supersede this cargo's provisional invoice only")
        price, amount = self._amount(quantities.payable_energy, final_price)
        due = amount if provisional is None else amount - provisional.amount
        return LNGCargoInvoice(kind=LNGInvoiceKind.FINAL, cargo_id=self.cargo.cargo_id,
                               energy=quantities.payable_energy, unit_price=price, amount=amount,
                               amount_due=due, supersedes=provisional)


@dataclass(frozen=True, slots=True)
class LNGCargoProgramme:
    """A multi-cargo strip: distinct cargoes in loading order, each a forward in its own right."""

    programme_id: str
    cargoes: tuple[LNGCargoForward, ...]

    def __post_init__(self):
        object.__setattr__(self, "programme_id", _text(self.programme_id, "programme"))
        cargoes = tuple(self.cargoes)
        if not cargoes or any(not isinstance(c, LNGCargoForward) for c in cargoes):
            raise ForwardValidationError("A cargo programme needs LNG cargo forwards")
        ids = [c.cargo.cargo_id for c in cargoes]
        if len(set(ids)) != len(ids):
            raise ForwardValidationError("Cargo identifiers must be distinct")
        object.__setattr__(self, "cargoes", tuple(sorted(cargoes, key=lambda c: c.cargo.loading_window.start)))

    def cargo(self, cargo_id: str) -> LNGCargoForward:
        for item in self.cargoes:
            if item.cargo.cargo_id == cargo_id:
                return item
        raise ForwardValidationError(f"No cargo {cargo_id}")

    def total_capacity(self, unit: str = "m^3") -> QuantityAmount:
        total = QuantityAmount.zero(unit)
        for item in self.cargoes:
            total = total + item.contracted_capacity.to(unit)
        return total

    def by_month(self) -> dict[str, tuple[str, ...]]:
        """Cargo ids by contract month label (loading month for FOB, delivery month for DES)."""
        months: dict[str, list[str]] = {}
        for item in self.cargoes:
            label = f"{item.contract_month.start:%Y-%m}"
            months.setdefault(label, []).append(item.cargo.cargo_id)
        return {label: tuple(ids) for label, ids in months.items()}

    def invoices_due(self, invoices: Iterable[LNGCargoInvoice]) -> Mapping[str, Money]:
        """Net amount due per cargo across its provisional and final invoices."""
        due: dict[str, Money] = {}
        for invoice in invoices:
            self.cargo(invoice.cargo_id)
            due[invoice.cargo_id] = due[invoice.cargo_id] + invoice.amount_due if invoice.cargo_id in due \
                else invoice.amount_due
        return due
