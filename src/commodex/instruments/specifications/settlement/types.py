"""Immutable product terms. Outcomes describe possibilities before settlement."""

from dataclasses import dataclass

from ..identifiers import _text
from .enums import SettlementEvent, SettlementMethod, SettlementOutcome, SettlementType
from .final_settlement import SettlementRoute
from .hybrid import HybridSettlementConvention, hybrid_outcomes
from .optional import SettlementElectionPolicy
from .payment_terms import PaymentTermsRule
from .rounding import RoundingSchedule
from .settlement_currency import SettlementCurrencyRule
from .settlement_quantity import SettlementQuantityRule
from .validation import validate_settlement_specification
from .variation_settlement import SettlementConvention


@dataclass(frozen=True, slots=True, kw_only=True)
class SettlementSpecification(SettlementRoute):
    """The method selects final discharge. Variation has its own Core rules."""

    variation: SettlementConvention | None = None
    quantity_rule: SettlementQuantityRule | None = None
    currency_rule: SettlementCurrencyRule | None = None
    calendar_id: str | None = None
    settlement_lag_days: int | None = None
    rounding: RoundingSchedule | None = None
    payment_terms: PaymentTermsRule | None = None
    election_policy: SettlementElectionPolicy | None = None
    hybrid: HybridSettlementConvention | None = None

    def __post_init__(self):
        SettlementRoute.__post_init__(self)
        if self.calendar_id is not None:
            object.__setattr__(self, "calendar_id", _text(self.calendar_id, "calendar_id"))
        self.validate()
        if self.hybrid is not None:
            if self.calendar_id is None:
                object.__setattr__(self, "calendar_id", self.hybrid.calendar_id)
            if self.settlement_lag_days is None:
                object.__setattr__(self, "settlement_lag_days", self.hybrid.settlement_lag_days)

    def validate(self) -> None:
        validate_settlement_specification(self)

    @property
    def daily_settlement_method(self) -> SettlementMethod | None:
        if self.variation and self.variation.event == SettlementEvent.DAILY_VARIATION:
            return self.variation.method
        return None

    @property
    def final_settlement_method(self) -> SettlementMethod | SettlementType:
        return self.method

    @property
    def outcomes(self) -> frozenset[SettlementOutcome]:
        results = set(super(SettlementSpecification, self).outcomes)
        if self.election_policy:
            results.add(SettlementOutcome.CONDITIONAL_ELECTION)
            for option in self.election_policy.options:
                results.update(option.outcomes)
        if self.hybrid:
            results.update(hybrid_outcomes(self.hybrid, self.delivery_mechanism))
        return frozenset(results)

    @property
    def requires_delivery(self) -> bool:
        return bool(self.outcomes.intersection((
            SettlementOutcome.PHYSICAL_DELIVERY, SettlementOutcome.COMMODITY_ENTITLEMENT_TRANSFER,
        )))
