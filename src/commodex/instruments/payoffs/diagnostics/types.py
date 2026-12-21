"""Audit records deliberately exclude context mappings and provider objects."""
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class ComponentLine:
    leg_id: str
    category: str
    amount: Decimal | None
    currency: str | None
    quantity: Decimal | None
    unit: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class AuditReport:
    payoff_id: str
    version: str | None
    mode: str
    status: str
    components: tuple[ComponentLine, ...]
    outstanding: tuple[str, ...]
    steps: tuple[tuple[str, str], ...]
    calculations: tuple[tuple[str, Decimal], ...]
    warnings: tuple[str, ...]
    context_fingerprint: str | None
    contractual_quantity: Decimal | None
    strike: Decimal | None
    analytical_amount: Decimal | None
    currency: str | None

    @property
    def realised_fraction(self):
        numbers = dict(self.calculations)
        if numbers.get("total_weight"):
            return numbers.get("realised_weight", Decimal(0)) / numbers["total_weight"]
        return None
