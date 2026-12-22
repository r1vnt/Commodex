"""General composition of forward legs.

A :class:`ForwardStructure` is a set of ordinary forward contracts, each kept
whole: its own direction, quantity, price, delivery location, maturity,
counterparties, credit arrangement and settlement. The structure adds only
what links them: a kind, leg roles, optional unit conversions into a common
unit for reporting, an optional agreement to settle at package level, and a
version history.

This is not a spread or basket engine. Spread and basket instruments that
pay on a combined price belong to their own future packages; here every leg
settles as the forward it is, unless the parties agreed package settlement.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from enum import StrEnum

from ...specifications.identifiers import _text
from ..exceptions import ForwardValidationError
from ..quantities.allocation import QuantityConversion
from ..quantities.fixed import QuantityAmount
from ..references import PartyReference

__all__ = [
    "ForwardStructure",
    "PackageSettlementTerms",
    "StructureKind",
    "StructureLeg",
    "multi_leg",
]


class StructureKind(StrEnum):
    MULTI_LEG = "multi_leg"
    CALENDAR_SPREAD = "calendar_spread"
    LOCATION_SPREAD = "location_spread"
    QUALITY_SPREAD = "quality_spread"
    INTERCOMMODITY_SPREAD = "intercommodity_spread"
    BASIS_PACKAGE = "basis_package"
    STRIP = "strip"
    BLOCK = "block"
    SEASONAL_PACKAGE = "seasonal_package"
    LINKED_FORWARDS = "linked_forwards"
    BACK_TO_BACK = "back_to_back"
    TRADE_CHAIN = "trade_chain"


@dataclass(frozen=True, slots=True, kw_only=True)
class StructureLeg:
    """One forward contract inside a structure, with its own parties and credit arrangement.

    ``conversion`` turns the leg's quantity unit into the structure's common
    unit (for example tonnes to barrels at an agreed factor). It is used for
    reporting only and never changes the contract.
    """

    leg_id: str
    contract: object
    buyer: PartyReference
    seller: PartyReference
    role: str = "leg"
    credit_reference: str | None = None
    conversion: QuantityConversion | None = None
    terminated: bool = False

    def __post_init__(self):
        object.__setattr__(self, "leg_id", _text(self.leg_id, "leg_id"))
        object.__setattr__(self, "role", _text(self.role, "role"))
        if not hasattr(self.contract, "instrument") or not hasattr(self.contract, "direction"):
            raise ForwardValidationError("A leg is a forward contract with an explicit direction")
        if not isinstance(self.buyer, PartyReference) or not isinstance(self.seller, PartyReference):
            raise ForwardValidationError("Each leg names its own buyer and seller")
        if self.buyer == self.seller:
            raise ForwardValidationError("A leg's buyer and seller must differ")
        if self.conversion is not None:
            if not isinstance(self.conversion, QuantityConversion):
                raise ForwardValidationError("Supply a quantity conversion")
            if self.conversion.from_unit != self.unit:
                raise ForwardValidationError(f"Leg {self.leg_id} is quoted in {self.unit}")

    # -- views of the contract ------------------------------------------------

    @property
    def instrument(self):
        return self.contract.instrument

    @property
    def instrument_id(self) -> str:
        return str(self.instrument.instrument_id)

    @property
    def direction(self) -> str:
        return str(self.contract.direction)

    @property
    def unit(self) -> str:
        return self.instrument.get_quantity_definition().unit

    @property
    def quantity(self) -> QuantityAmount:
        return QuantityAmount(self.instrument.quantity_terms.quantity, self.unit)

    @property
    def commodity_id(self) -> str:
        return str(self.instrument.commodity.commodity_id)

    @property
    def delivery_period(self) -> tuple[date | None, date | None]:
        terms, periods = self.instrument.delivery_terms, self.instrument.periods
        if terms.delivery_start or terms.delivery_end:
            return terms.delivery_start, terms.delivery_end
        if periods.delivery is not None:
            from ..periods.delivery_periods import delivery_dates

            return delivery_dates(periods.delivery)
        return None, self.instrument.maturity_date

    @property
    def location(self):
        return self.instrument.delivery_terms.location_reference

    @property
    def grade(self):
        return self.instrument.delivery_terms.grade_reference

    @property
    def specification_id(self) -> str:
        return str(self.instrument.specification.specification_id)

    @property
    def counterparty(self) -> PartyReference:
        """The party the leg's holder faces."""
        return self.seller if self.direction == "buy" else self.buyer

    def quantity_in(self, unit: str) -> QuantityAmount:
        if unit == self.unit:
            return self.quantity
        if self.conversion is None or self.conversion.to_unit != unit:
            raise ForwardValidationError(f"Leg {self.leg_id} needs an agreed conversion from {self.unit} to {unit}")
        return self.conversion.apply(self.quantity)

    def signed_quantity_in(self, unit: str) -> QuantityAmount:
        amount = self.quantity_in(unit)
        return amount if self.direction == "buy" else amount.scaled(-1)


@dataclass(frozen=True, slots=True, kw_only=True)
class PackageSettlementTerms:
    """The parties' agreement to settle the legs together, under a named netting agreement."""

    agreement_id: str
    netting_agreement: object
    description: str = ""

    def __post_init__(self):
        object.__setattr__(self, "agreement_id", _text(self.agreement_id, "agreement_id"))
        if self.netting_agreement is None:
            raise ForwardValidationError("Package settlement needs the netting agreement itself")


@dataclass(frozen=True, slots=True, kw_only=True)
class ForwardStructure:
    structure_id: str
    kind: StructureKind
    legs: tuple[StructureLeg, ...]
    revision: int = 1
    common_unit: str | None = None
    package_settlement: PackageSettlementTerms | None = None
    attributes: dict = field(default_factory=dict)
    previous: ForwardStructure | None = field(default=None, repr=False, compare=False)
    change: str = "created"

    def __post_init__(self):
        object.__setattr__(self, "structure_id", _text(self.structure_id, "structure_id"))
        object.__setattr__(self, "kind", StructureKind(self.kind))
        legs = tuple(self.legs)
        if not all(isinstance(leg, StructureLeg) for leg in legs):
            raise ForwardValidationError("Supply structure legs")
        if len(legs) < 2 and self.kind is not StructureKind.STRIP:
            raise ForwardValidationError("A structure has at least two legs")
        if not legs:
            raise ForwardValidationError("A structure has at least one leg")
        for name, values in (("leg id", [leg.leg_id for leg in legs]),
                             ("instrument", [leg.instrument_id for leg in legs])):
            if len(values) != len(set(values)):
                raise ForwardValidationError(f"Repeated {name} in structure")
        object.__setattr__(self, "legs", legs)
        if type(self.revision) is not int or self.revision < 1:
            raise ForwardValidationError("Supply a positive structure revision")
        if self.previous is not None and (self.previous.structure_id != self.structure_id
                                          or self.previous.revision != self.revision - 1):
            raise ForwardValidationError("Broken structure revision chain")
        if self.package_settlement is not None and not isinstance(self.package_settlement, PackageSettlementTerms):
            raise ForwardValidationError("Supply package settlement terms")
        if self.common_unit is not None:
            for leg in legs:
                leg.quantity_in(self.common_unit)

    # -- views ----------------------------------------------------------------

    @property
    def active_legs(self) -> tuple[StructureLeg, ...]:
        return tuple(leg for leg in self.legs if not leg.terminated)

    def leg(self, leg_id: str) -> StructureLeg:
        for leg in self.legs:
            if leg.leg_id == leg_id:
                return leg
        raise ForwardValidationError(f"Unknown leg {leg_id}")

    def legs_with_role(self, role: str) -> tuple[StructureLeg, ...]:
        return tuple(leg for leg in self.active_legs if leg.role == role)

    def net_quantity(self) -> QuantityAmount:
        """Bought minus sold across active legs in the common unit. Reporting only, never a netting right."""
        if self.common_unit is None:
            raise ForwardValidationError("Set a common unit to add legs together")
        total = QuantityAmount(0, self.common_unit)
        for leg in self.active_legs:
            total = total + leg.signed_quantity_in(self.common_unit)
        return total

    def history(self) -> tuple[ForwardStructure, ...]:
        """Every revision, oldest first."""
        chain, current = [], self
        while current is not None:
            chain.append(current)
            current = current.previous
        return tuple(reversed(chain))

    def leg_versions(self) -> dict[str, tuple[str, ...]]:
        """Each leg's instrument versions across the structure's revisions."""
        versions: dict[str, list[str]] = {}
        for revision in self.history():
            for leg in revision.legs:
                seen = versions.setdefault(leg.leg_id, [])
                version = str(leg.instrument.version)
                if not seen or seen[-1] != version:
                    seen.append(version)
        return {key: tuple(value) for key, value in versions.items()}

    # -- changes (each one a new revision) ------------------------------------

    def _revise(self, legs, change: str, **changes) -> ForwardStructure:
        return replace(self, legs=tuple(legs), revision=self.revision + 1, previous=self, change=change, **changes)

    def replace_leg(self, leg_id: str, contract, *, change: str) -> ForwardStructure:
        """Swap in an amended contract for one leg; it must be the same instrument with a new version."""
        old = self.leg(leg_id)
        if str(contract.instrument.instrument_id) != old.instrument_id:
            raise ForwardValidationError("A leg amendment keeps the leg's instrument")
        if str(contract.instrument.version) == str(old.instrument.version):
            raise ForwardValidationError("The amended leg needs a new instrument version")
        return self._revise((replace(leg, contract=contract) if leg is old else leg for leg in self.legs), change)

    def terminate_leg(self, leg_id: str, *, remaining=None, reason: str) -> ForwardStructure:
        """End a leg, or with ``remaining`` (an amended contract) reduce it; other legs are untouched."""
        old = self.leg(leg_id)
        if old.terminated:
            raise ForwardValidationError(f"Leg {leg_id} is already terminated")
        if remaining is None:
            legs = (replace(leg, terminated=True) if leg is old else leg for leg in self.legs)
            return self._revise(legs, f"terminated {leg_id}: {reason}")
        if remaining.instrument.quantity_terms.quantity >= old.instrument.quantity_terms.quantity:
            raise ForwardValidationError("A partial termination reduces the leg's quantity")
        return self.replace_leg(leg_id, remaining, change=f"partially terminated {leg_id}: {reason}")

    # -- settlement -----------------------------------------------------------

    def settle_legs(self, context, *, payment_dates, inputs=None, settlement_id=None):
        """Settle each active leg on its own, with its own parties and payment date."""
        from ..settlement.final import final_settlement

        inputs = dict(inputs or {})
        unknown = (set(inputs) | set(payment_dates)) - {leg.leg_id for leg in self.legs}
        if unknown:
            raise ForwardValidationError(f"Unknown legs: {sorted(unknown)}")
        prefix = settlement_id or self.structure_id
        return tuple(
            final_settlement(leg.contract, context, settlement_id=f"{prefix}:{leg.leg_id}", buyer=leg.buyer,
                             seller=leg.seller, payment_date=payment_dates.get(leg.leg_id), period_id=leg.leg_id,
                             **inputs.get(leg.leg_id, {}))
            for leg in self.active_legs
        )

    def settle_package(self, settlements, *, perspective_party=None):
        """Net the leg settlements, only under the agreed package settlement terms."""
        from ..settlement.netting import SettlementMode, settle, under_agreement

        if self.package_settlement is None:
            raise ForwardValidationError("The legs settle separately: no package settlement was agreed")
        terms = self.package_settlement
        tagged = [under_agreement(s, terms.agreement_id) for s in settlements]
        return settle(tagged, mode=SettlementMode.NET, agreements=[terms.netting_agreement],
                      perspective_party=perspective_party)


def multi_leg(structure_id: str, legs, **options) -> ForwardStructure:
    return ForwardStructure(structure_id=structure_id, kind=StructureKind.MULTI_LEG, legs=tuple(legs), **options)


def _require(condition: bool, message: str):
    if not condition:
        raise ForwardValidationError(message)


def _distinct(legs, key, what: str):
    values = [key(leg) for leg in legs]
    _require(len(set(values)) == len(values), f"Each leg needs a different {what}")

