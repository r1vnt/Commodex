"""Environmental futures: carbon allowances, offsets and certificates.

These deliver by registry transfer. Eligible vintages, programmes and
projects, the registry and the compliance deadlines are configuration
supplied by the user; a lot that does not state an attribute the rules
restrict is reported as incomplete, never as eligible.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import ClassVar

from ..enums import DeliveryStyle
from ..exceptions import FuturesValidationError
from .common import SectorContract, UnitEligibility, UnitLot, UnitLotCheck, text

__all__ = [
    "CarbonAllowanceFuture",
    "ComplianceDeadline",
    "OffsetFuture",
    "UnitDeliveryCheck",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class ComplianceDeadline:
    """Units for ``period`` must be surrendered by ``surrender_by``."""

    period: str
    surrender_by: date
    source: str = "programme rules"

    def __post_init__(self):
        object.__setattr__(self, "period", text(self.period, "period"))
        if not isinstance(self.surrender_by, date):
            raise FuturesValidationError("surrender_by is a date")


@dataclass(frozen=True, slots=True, kw_only=True)
class UnitDeliveryCheck:
    required: Decimal
    lots: tuple[UnitLotCheck, ...]

    @property
    def eligible_quantity(self) -> Decimal:
        return sum((c.lot.quantity for c in self.lots if c.eligible), Decimal(0))

    @property
    def shortfall(self) -> Decimal:
        return max(self.required - self.eligible_quantity, Decimal(0))

    @property
    def incomplete(self) -> tuple[UnitLotCheck, ...]:
        return tuple(c for c in self.lots if c.missing)

    @property
    def satisfied(self) -> bool:
        return self.shortfall == 0 and not self.incomplete


@dataclass(frozen=True, slots=True, kw_only=True)
class _RegistryUnits(SectorContract):
    eligibility: UnitEligibility
    registry_id: str | None = None

    def _check_registry(self) -> None:
        if not isinstance(self.eligibility, UnitEligibility):
            self._fail("eligibility is a UnitEligibility")
        if self.deliverable:
            self._require_deliverable("Registry delivery")
            terms = self.contract.delivery_terms
            if terms.delivery_style is not DeliveryStyle.REGISTRY_TRANSFER:
                self._fail("delivers by registry transfer")
            registry = self.registry_id or terms.registry_id
            if registry is None:
                self._fail("registry delivery names its registry")
            if terms.registry_id is not None and terms.registry_id != registry:
                self._fail(f"registry {registry} differs from the delivery terms' {terms.registry_id}")
            object.__setattr__(self, "registry_id", registry)
            if self.eligibility.registry_id is None:
                object.__setattr__(self, "eligibility", replace(self.eligibility, registry_id=registry))
            elif self.eligibility.registry_id != registry:
                self._fail("the eligibility rules name another registry")

    def check_lots(self, lots: Iterable[UnitLot], *, contracts: int) -> UnitDeliveryCheck:
        """Whether ``lots`` deliver ``contracts`` contracts of eligible units."""
        if type(contracts) is not int or contracts <= 0:
            raise FuturesValidationError("contracts is a positive whole number")
        required = self.contract.economics.contract_size * contracts
        return UnitDeliveryCheck(required=required, lots=tuple(self.eligibility.check(lot) for lot in lots))


@dataclass(frozen=True, slots=True, kw_only=True)
class CarbonAllowanceFuture(_RegistryUnits):
    """Carbon allowances: registry transfer, eligible vintages and compliance deadlines."""

    sector: ClassVar[str] = "carbon allowances"

    compliance_deadlines: tuple[ComplianceDeadline, ...] = ()

    def _check(self) -> None:
        self._check_registry()
        deadlines = tuple(sorted(self.compliance_deadlines, key=lambda d: d.surrender_by))
        if len({d.period for d in deadlines}) != len(deadlines):
            self._fail("one compliance deadline per period")
        object.__setattr__(self, "compliance_deadlines", deadlines)

    def next_deadline(self, on: date) -> ComplianceDeadline | None:
        """The first compliance deadline on or after ``on``."""
        return next((d for d in self.compliance_deadlines if d.surrender_by >= on), None)

    def delivers_before_deadline(self, period: str) -> bool:
        """True when the contract's last delivery day is on or before ``period``'s surrender deadline."""
        deadline = next((d for d in self.compliance_deadlines if d.period == period), None)
        if deadline is None:
            raise FuturesValidationError(f"No compliance deadline is stated for {period}")
        terms = self.contract.delivery_terms
        last = terms.delivery_end if terms is not None and terms.delivery_end is not None \
            else self.contract.maturity.end
        return last <= deadline.surrender_by


@dataclass(frozen=True, slots=True, kw_only=True)
class OffsetFuture(_RegistryUnits):
    """Offsets and certificates: programme, vintage and project eligibility."""

    sector: ClassVar[str] = "offsets and certificates"

    def _check(self) -> None:
        self._check_registry()
        if not self.eligibility.programmes:
            self._fail("offsets and certificates name their eligible programmes")
