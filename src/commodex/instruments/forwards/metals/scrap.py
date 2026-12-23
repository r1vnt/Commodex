"""Scrap forwards: scrap grades, contamination and recoverable metal content.

Contamination above the allowance is deducted from the payable weight
(for example 3% non-metallics against a 1% allowance deducts 2%), and
recoverable content is the payable weight times the agreed metal content
and recovery, so the buyer pays for metal it can recover, not gross weight.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from ...cashflows.money import _exact_decimal
from ...specifications.identifiers import _text
from ..commodity import fraction
from ..exceptions import ForwardValidationError, MissingForwardInputError
from ..quantities.fixed import QuantityAmount
from .common import MetalForward

__all__ = ["ContaminationAllowance", "ScrapForward", "ScrapOutcome"]


@dataclass(frozen=True, slots=True, kw_only=True)
class ContaminationAllowance:
    """A contaminant's allowed fraction of gross weight; above ``rejection`` the lot may be rejected."""

    contaminant: str
    allowance: Decimal
    rejection: Decimal | None = None

    def __post_init__(self):
        object.__setattr__(self, "contaminant", _text(self.contaminant, "contaminant"))
        object.__setattr__(self, "allowance", fraction(self.allowance, "allowance"))
        if self.rejection is not None:
            object.__setattr__(self, "rejection", fraction(self.rejection, "rejection level"))
            if self.rejection <= self.allowance:
                raise ForwardValidationError("The rejection level must exceed the allowance")


@dataclass(frozen=True, slots=True, kw_only=True)
class ScrapOutcome:
    gross: QuantityAmount
    deducted: QuantityAmount
    payable: QuantityAmount
    recoverable: QuantityAmount
    rejectable: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class ScrapForward(MetalForward):
    ferrous: bool
    scrap_grade: str
    metal_content: Decimal
    recovery: Decimal = Decimal(1)
    contamination: tuple[ContaminationAllowance, ...] = ()

    def __post_init__(self):
        MetalForward.__post_init__(self)
        if type(self.ferrous) is not bool:
            raise ForwardValidationError("State whether the scrap is ferrous")
        object.__setattr__(self, "scrap_grade", _text(self.scrap_grade, "scrap grade"))
        object.__setattr__(self, "metal_content", fraction(self.metal_content, "metal content"))
        object.__setattr__(self, "recovery", fraction(self.recovery, "recovery"))
        object.__setattr__(self, "contamination", tuple(self.contamination))
        if any(not isinstance(c, ContaminationAllowance) for c in self.contamination):
            raise ForwardValidationError("Expected contamination allowances")

    def assess(self, gross: QuantityAmount, contamination: Mapping[str, object]) -> ScrapOutcome:
        """Payable and recoverable weight from measured contaminant fractions."""
        if missing := {c.contaminant for c in self.contamination} - set(contamination):
            raise MissingForwardInputError(f"Missing contamination readings {sorted(missing)}")
        excess, rejectable = Decimal(0), []
        for allowance in self.contamination:
            reading = fraction(contamination[allowance.contaminant], allowance.contaminant)
            if allowance.rejection is not None and reading > allowance.rejection:
                rejectable.append(allowance.contaminant)
            excess += max(reading - allowance.allowance, Decimal(0))
        if excess >= 1:
            raise ForwardValidationError("Contamination deductions exceed the gross weight")
        deducted = gross.scaled(excess)
        payable = gross - deducted
        recoverable = payable.scaled(_exact_decimal(self.metal_content * self.recovery, "recoverable fraction"))
        return ScrapOutcome(gross=gross, deducted=deducted, payable=payable, recoverable=recoverable,
                            rejectable=tuple(rejectable))
