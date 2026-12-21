"""Immutable contractual determination and observation audit trail."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from ...cashflows.money import Money
from ...observables.resolution import ObservationResolution


class PriceStatus(StrEnum):
    UNRESOLVED = "unresolved"
    PROVISIONAL = "provisional"
    FINAL = "final"


@dataclass(frozen=True, slots=True, kw_only=True)
class SpotPricingResult:
    status: PriceStatus
    currency: str
    quotation_unit: str
    unit_price: Decimal | None = None
    consideration: Money | None = None
    settlement_amount: Money | None = None
    payable_record_id: str | None = None
    resolutions: tuple[ObservationResolution, ...] = ()
    outstanding: tuple[str, ...] = ()
    correction_reference: str | None = None
    dispute_reference: str | None = None

    @property
    def is_resolved(self):
        return self.status != PriceStatus.UNRESOLVED and not self.outstanding
