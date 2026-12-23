"""Chemical forwards: future supplies of industrial chemicals.

Many chemicals trade in solution but are priced on a stated concentration
basis (caustic soda on a 100% NaOH basis, sulphuric acid at 98%). With a
``concentration_basis``, :meth:`ChemicalForward.payable_quantity` converts a
delivered solution to the priced basis using the measured concentration.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from ...spot.industrial.chemicals import ChemicalType
from ..commodity import fraction, references
from ..exceptions import ForwardValidationError
from ..quantities.fixed import QuantityAmount
from .common import IndustrialForward

__all__ = ["ChemicalForward", "ChemicalType", "valid_cas_number"]

_CAS = re.compile(r"^(\d{2,7})-(\d{2})-(\d)$")


def valid_cas_number(value: str) -> bool:
    """A CAS registry number in its standard form with a correct check digit."""
    match = _CAS.match(value)
    if not match:
        return False
    digits = (match.group(1) + match.group(2))[::-1]
    return sum(int(d) * (i + 1) for i, d in enumerate(digits)) % 10 == int(match.group(3))


@dataclass(frozen=True, slots=True, kw_only=True)
class ChemicalForward(IndustrialForward):
    chemical: str
    chemical_type: ChemicalType = ChemicalType.OTHER
    cas_number: str | None = None
    concentration_basis: Decimal | None = None
    hazard_classifications: tuple[str, ...] = ()

    def __post_init__(self):
        IndustrialForward.__post_init__(self)
        if not isinstance(self.chemical, str) or not self.chemical.strip():
            raise ForwardValidationError("Name the chemical")
        object.__setattr__(self, "chemical_type", ChemicalType(self.chemical_type))
        if self.cas_number is not None and not valid_cas_number(self.cas_number):
            raise ForwardValidationError(f"{self.cas_number!r} is not a valid CAS registry number")
        if self.concentration_basis is not None:
            basis = fraction(self.concentration_basis, "concentration basis")
            if basis == 0:
                raise ForwardValidationError("A concentration basis must be positive")
            object.__setattr__(self, "concentration_basis", basis)
        object.__setattr__(self, "hazard_classifications",
                           references(self.hazard_classifications, "hazard classification"))

    def payable_quantity(self, delivered: QuantityAmount, *, concentration) -> QuantityAmount:
        """Delivered solution restated on the contract's concentration basis."""
        if self.concentration_basis is None:
            raise ForwardValidationError("The contract is not priced on a concentration basis")
        measured = fraction(concentration, "measured concentration")
        return delivered.scaled(measured / self.concentration_basis)
